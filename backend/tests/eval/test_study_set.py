"""
neurodocs evaluation: 1 PDF + 1 Word file, 10 questions (7 answerable, 3 not).

For every answerable question the answer must cite the expected file AND the
expected page (PDF) or section (Word), both in the cited sources and in the
"Source: ..." line of the answer text. For every unanswerable question the
answer must be exactly the not-found message with no sources.

Two modes, same test:
- offline (default, runs in CI): real parsing, chunking, Postgres + pgvector,
  refusal gate and citation building; Gemini is replaced by the deterministic
  stand-ins in standins.py.
- live: RUN_LIVE_EVAL=1 GOOGLE_API_KEY=... pytest tests/eval -s
  Real gemini-embedding-001 and the real chat model, with the production
  MIN_RELEVANCE_SCORE (override it with the env var to experiment).

Each run writes a Markdown results table to tests/eval/results/latest-<mode>.md
and prints it.
"""
import json
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.database.connection import async_session
from app.models import User
from app.services import gemini
from app.services.chat_service import NOT_FOUND_ANSWER
from app.services.retrieval_service import retrieve_relevant_chunks
from tests.conftest import LIVE_EVAL
from tests.eval import standins
from tests.helpers import register, upload

HERE = Path(__file__).resolve().parent
SET = json.loads((HERE / "questions.json").read_text())
MODE = "live" if LIVE_EVAL else "offline"

pytestmark = pytest.mark.live_gemini


def _expected_label(expect: dict) -> str:
    if "page" in expect:
        return f"{expect['file']}, p. {expect['page']}"
    return f"{expect['file']}, section '{expect['section']}'"


def _sentences(body: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?])\s+", body.strip()) if s.strip()])


def _check(expect, answer: str, citations: list[dict]) -> tuple[bool, str]:
    if expect == "not_found":
        ok = answer.strip() == NOT_FOUND_ANSWER and not citations
        return ok, "not-found message" if ok else "answered instead of refusing"
    label = _expected_label(expect)
    cited_ok = any(
        c["filename"] == expect["file"]
        and (c.get("page_number") == expect.get("page") if "page" in expect else c.get("section") == expect["section"])
        for c in citations
    )
    line_ok = f"Source: {label}" in answer.splitlines()
    body = "\n".join(line for line in answer.splitlines() if not line.startswith("Source: "))
    short = _sentences(body) <= 4
    if cited_ok and line_ok and short:
        return True, "correct citation"
    problems = []
    if not cited_ok:
        problems.append("wrong/missing citation")
    if not line_ok:
        problems.append("Source line missing")
    if not short:
        problems.append("longer than 4 sentences")
    return False, ", ".join(problems)


async def test_study_set(client, monkeypatch):
    if MODE == "offline":
        monkeypatch.setattr(gemini, "embed_texts", standins.embed_texts)
        monkeypatch.setattr(gemini, "stream_generate", standins.stream_generate)
        monkeypatch.setattr(settings, "MIN_RELEVANCE_SCORE", standins.OFFLINE_MIN_RELEVANCE)
    else:
        import os

        default = type(settings).model_fields["MIN_RELEVANCE_SCORE"].default  # the production value
        monkeypatch.setattr(settings, "MIN_RELEVANCE_SCORE", float(os.environ.get("MIN_RELEVANCE_SCORE", default)))
        monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)

    h = await register(client, "student@example.com")
    for name in SET["files"]:
        r, doc = await upload(client, h, name, (HERE / "fixtures" / name).read_bytes())
        assert r.status_code == 201, r.text
        assert doc["status"] == "ready", doc

    async with async_session() as db:
        user_id = (await db.execute(select(User.id).where(User.email == "student@example.com"))).scalar_one()

    rows, failures = [], []
    for q in SET["questions"]:
        async with async_session() as db:
            top = await retrieve_relevant_chunks(db, q["question"], user_id, top_k=1)
        top_sim = top[0]["similarity"] if top else 0.0
        conv = (await client.post("/api/chat/conversations", headers=h, json={})).json()
        r = await client.post(f"/api/chat/conversations/{conv['id']}/ask", headers=h, json={"question": q["question"]})
        assert r.status_code == 200, r.text
        data = r.json()
        answer, citations = data["answer"] or (data["error"] or ""), data["citations"]
        ok, why = _check(q["expect"], answer, citations)
        expected = "not in the files" if q["expect"] == "not_found" else _expected_label(q["expect"])
        got = "not-found message" if answer.strip() == NOT_FOUND_ANSWER else (
            "; ".join(dict.fromkeys(c["label"] for c in citations)) or "(no source)"
        )
        rows.append((q["id"], q["question"], expected, got, f"{top_sim:.2f}", "PASS" if ok else "FAIL", why, answer))
        if not ok:
            failures.append(q["id"])

    passed = len(rows) - len(failures)
    lines = [
        f"# neurodocs evaluation ({MODE} run)",
        "",
        f"Result: **{passed}/{len(rows)} passed**. Refusal threshold (MIN_RELEVANCE_SCORE): "
        f"{settings.MIN_RELEVANCE_SCORE:.2f}" + (" on the lexical stand-in scale" if MODE == "offline" else ""),
        "",
        "| # | Question | Expected | Got | Top similarity | Result |",
        "|---|---|---|---|---|---|",
    ]
    for qid, question, expected, got, sim, result, why, _ in rows:
        lines.append(f"| {qid} | {question} | {expected} | {got} | {sim} | {result} ({why}) |")
    lines += ["", "## Answers", ""]
    for qid, question, *_, answer in rows:
        lines.append(f"**{qid}. {question}**\n\n" + "\n".join(f"> {line}" if line else ">" for line in answer.splitlines()) + "\n")
    report = "\n".join(lines) + "\n"
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"latest-{MODE}.md").write_text(report)
    print("\n" + report)
    assert not failures, f"Questions failed: {failures}\n\n{report}"
