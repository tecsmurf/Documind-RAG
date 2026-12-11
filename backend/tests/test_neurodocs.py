"""neurodocs: Word support, citation metadata, refusal gate, answer format, swappable LLM."""
import io
import zipfile

import docx
from sqlalchemy import select

from app.core.config import settings
from app.database.connection import async_session
from app.models import Chunk
from app.services import llm
from app.services.chat_service import NOT_FOUND_ANSWER, SYSTEM_PROMPT, finalize_answer, is_not_found
from app.services.citations import citation_label
from app.services.docx_service import chunk_docx, extract_docx
from tests.helpers import make_pdf, register, upload


def make_docx(build) -> bytes:
    document = docx.Document()
    build(document)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def chapter(document):
    document.add_heading("Chapter 3: Plant Biology", level=0)
    document.add_heading("Photosynthesis", level=1)
    document.add_paragraph("Photosynthesis happens in chloroplasts and makes glucose from carbon dioxide and water.")
    document.add_heading("Limiting Factors", level=2)
    document.add_paragraph("Light intensity, carbon dioxide and temperature limit the rate.")
    document.add_heading("Transpiration", level=1)
    document.add_paragraph("Water evaporates from leaves through stomata.")
    table = document.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Factor", "Effect"
    table.rows[1].cells[0].text, table.rows[1].cells[1].text = "Humidity", "Decreases the rate"


# --------------------------------------------------------------------------- #
# Word parsing
# --------------------------------------------------------------------------- #
def test_docx_sections_and_heading_paths():
    chunks = chunk_docx(extract_docx(make_docx(chapter)))
    meta = [c["metadata"] for c in chunks]
    assert [m["section"] for m in meta] == ["Photosynthesis", "Limiting Factors", "Transpiration"]
    assert meta[1]["heading_path"] == ["Chapter 3: Plant Biology", "Photosynthesis", "Limiting Factors"]
    assert all(c["page_number"] is None for c in chunks)  # Word has no reliable pages: none invented
    # the table is kept, as text, inside its section
    assert "Humidity | Decreases the rate" in chunks[2]["content"]
    # heading path prefixed for retrieval
    assert chunks[0]["content"].startswith("Chapter 3: Plant Biology › Photosynthesis\n\n")


def test_docx_without_headings_uses_paragraph_numbers():
    def plain(document):
        for i in range(1, 6):
            document.add_paragraph(f"Paragraph number {i} talks about topic {i}. " * 20)

    chunks = chunk_docx(extract_docx(make_docx(plain)), chunk_size=900, chunk_overlap=0)
    assert len(chunks) > 1 and all("section" not in c["metadata"] for c in chunks)
    assert chunks[0]["metadata"]["paragraph_start"] == 1
    assert chunks[-1]["metadata"]["paragraph_end"] == 5
    label = citation_label("Essay.docx", None, chunks[0]["metadata"])
    assert label.startswith("Essay.docx, para")


def test_docx_bold_lines_count_as_headings_when_no_styles():
    def bold(document):
        document.add_paragraph().add_run("Osmosis").bold = True
        document.add_paragraph("Osmosis is the diffusion of water across a partially permeable membrane.")

    chunks = chunk_docx(extract_docx(make_docx(bold)))
    assert chunks[0]["metadata"]["section"] == "Osmosis"


def test_citation_labels():
    assert citation_label("Biology_Notes.pdf", 12, {}) == "Biology_Notes.pdf, p. 12"
    assert citation_label("Chapter3.docx", None, {"section": "Photosynthesis"}) == "Chapter3.docx, section 'Photosynthesis'"
    assert citation_label("e.docx", None, {"paragraph_start": 4, "paragraph_end": 6}) == "e.docx, paras. 4-6"
    assert citation_label("e.docx", None, {"paragraph_start": 4, "paragraph_end": 4}) == "e.docx, para. 4"
    assert citation_label("notes.txt", None, None) == "notes.txt"


# --------------------------------------------------------------------------- #
# Upload + metadata stored on every chunk
# --------------------------------------------------------------------------- #
async def test_docx_upload_stores_section_metadata(client, fake_gemini):
    h = await register(client, "word@example.com")
    r, doc = await upload(client, h, "Chapter3.docx", make_docx(chapter))
    assert r.status_code == 201 and doc["status"] == "ready" and doc["file_type"] == "docx"
    async with async_session() as db:
        metas = (await db.execute(select(Chunk.chunk_metadata).where(Chunk.document_id == doc["id"]))).scalars().all()
    assert {m["section"] for m in metas} == {"Photosynthesis", "Limiting Factors", "Transpiration"}
    assert all(m["filename"] == "Chapter3.docx" and m["citation"].startswith("Chapter3.docx, section '") for m in metas)


async def test_pdf_chunks_store_file_and_page(client, fake_gemini):
    h = await register(client, "pdf@example.com")
    _, doc = await upload(client, h, "Biology_Notes.pdf", make_pdf(["Cells have membranes.", "Mitosis has phases."]))
    async with async_session() as db:
        metas = (await db.execute(select(Chunk.chunk_metadata).where(Chunk.document_id == doc["id"]))).scalars().all()
    assert sorted(m["citation"] for m in metas) == ["Biology_Notes.pdf, p. 1", "Biology_Notes.pdf, p. 2"]


async def test_docx_rejections(client, fake_gemini):
    h = await register(client, "bad@example.com")
    r, _ = await upload(client, h, "old.doc", b"\xd0\xcf\x11\xe0 old binary word")
    assert r.status_code == 415 and ".docx" in r.json()["detail"]
    r, _ = await upload(client, h, "fake.docx", b"just text, not a zip")
    assert r.status_code == 415

    # A ZIP that is not a Word document is refused while processing, with a safe message.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    _, doc = await upload(client, h, "notword.docx", buf.getvalue())
    assert doc["status"] == "error" and "not a valid Word document" in doc["error_message"]

    # ZIP bomb: huge compression ratio is refused before inflating.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "a" * 30_000_000)
    _, doc = await upload(client, h, "bomb.docx", buf.getvalue())
    assert doc["status"] == "error" and "too complex" in doc["error_message"]


# --------------------------------------------------------------------------- #
# Refusal gate + answer format
# --------------------------------------------------------------------------- #
async def _ask(client, h, question):
    conv = (await client.post("/api/chat/conversations", headers=h, json={})).json()
    r = await client.post(f"/api/chat/conversations/{conv['id']}/ask", headers=h, json={"question": question})
    assert r.status_code == 200
    return r.json()


async def test_below_threshold_returns_not_found_without_calling_llm(client, fake_gemini):
    h = await register(client, "gate@example.com")
    await upload(client, h, "Chapter3.docx", make_docx(chapter))
    settings.MIN_RELEVANCE_SCORE = 0.99
    calls = len(fake_gemini.generate_calls)
    data = await _ask(client, h, "Who won the 2018 World Cup?")
    assert data["answer"] == NOT_FOUND_ANSWER and data["citations"] == []
    assert len(fake_gemini.generate_calls) == calls  # the model never saw it


async def test_answer_ends_with_source_line_for_section(client, fake_gemini):
    h = await register(client, "cite@example.com")
    await upload(client, h, "Chapter3.docx", make_docx(chapter))
    fake_gemini.answer_parts = ["Light, carbon dioxide and temperature limit it [1]."]
    data = await _ask(client, h, "Which factors limit the rate of photosynthesis?")
    assert data["answer"].splitlines()[-1].startswith("Source: Chapter3.docx, section '")
    assert len(data["citations"]) == 1 and data["citations"][0]["label"] in data["answer"]


async def test_model_refusal_is_normalised(client, fake_gemini):
    h = await register(client, "refuse@example.com")
    await upload(client, h, "Chapter3.docx", make_docx(chapter))
    fake_gemini.answer_parts = ["I couldn’t find this in your uploaded materials."]
    data = await _ask(client, h, "What are the stages of the Krebs cycle?")
    assert data["answer"] == NOT_FOUND_ANSWER and data["citations"] == []


def _cites(*labels):
    return [{"index": i, "label": label} for i, label in enumerate(labels, start=1)]


def test_finalize_answer_rules():
    cites = _cites("A.pdf, p. 1", "A.pdf, p. 1", "B.docx, section 'X'")
    # invalid marker dropped, model-written Source line removed, duplicate locations merged
    content, used = finalize_answer("Fact one [1]. Fact two [2][9].\nSource: made-up.pdf, p. 99", cites)
    assert content == "Fact one [1]. Fact two [2].\n\nSource: A.pdf, p. 1"
    assert [c["index"] for c in used] == [1, 2]
    # no markers: attributed to the best passage
    content, used = finalize_answer("Plain answer.", cites)
    assert content.endswith("Source: A.pdf, p. 1") and len(used) == 1
    # refusal
    assert finalize_answer("I couldn't find this in your uploaded materials.", cites) == (NOT_FOUND_ANSWER, [])
    assert is_not_found("i COULD NOT find this in your uploaded materials")
    # a refusal with a stray marker is still a refusal, with no sources
    assert finalize_answer("I couldn't find this in your uploaded materials [1].", cites) == (NOT_FOUND_ANSWER, [])
    # a partial answer that mentions what is missing keeps its source
    content, used = finalize_answer(
        "Auxin makes shoots bend towards light [3]. The rest is not in your uploaded materials.", cites
    )
    assert content.endswith("Source: B.docx, section 'X'") and [c["index"] for c in used] == [3]


def test_prompt_demands_short_grounded_answers():
    assert NOT_FOUND_ANSWER in SYSTEM_PROMPT and "3-4 sentences" in SYSTEM_PROMPT
    assert "Do not use general knowledge" in SYSTEM_PROMPT


# --------------------------------------------------------------------------- #
# Swappable LLM
# --------------------------------------------------------------------------- #
async def test_llm_provider_is_swappable(client, fake_gemini, monkeypatch):
    seen = {}

    async def other_provider(system_prompt, messages):
        seen["system"], seen["messages"] = system_prompt, messages
        yield "Answer from another vendor [1]."

    llm.register_provider("other", other_provider)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "other")
    h = await register(client, "swap@example.com")
    await upload(client, h, "Chapter3.docx", make_docx(chapter))
    calls = len(fake_gemini.generate_calls)
    data = await _ask(client, h, "Where does photosynthesis happen?")
    assert data["answer"].startswith("Answer from another vendor [1].")
    assert len(fake_gemini.generate_calls) == calls  # Gemini chat not used
    assert seen["system"] == SYSTEM_PROMPT and seen["messages"][-1]["role"] == "user"
    assert "<reference_documents>" in seen["messages"][-1]["content"]


async def test_unknown_llm_provider_fails_safely(client, fake_gemini, monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "does-not-exist")
    h = await register(client, "unknown@example.com")
    await upload(client, h, "Chapter3.docx", make_docx(chapter))
    conv = (await client.post("/api/chat/conversations", headers=h, json={})).json()
    r = await client.post(f"/api/chat/conversations/{conv['id']}/ask", headers=h, json={"question": "Where?"})
    assert r.status_code == 502 and "not configured" in r.json()["detail"]
