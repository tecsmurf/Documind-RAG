"""
Word (.docx) processing with section-aware citations
====================================================

    validate the ZIP container (size, entry count, compression ratio)
         ↓
    walk the body in order (paragraphs AND tables) with python-docx
         ↓
    track the heading outline (Title / Heading 1-9 styles, outline levels,
    or bold one-line headings when a file uses no heading styles)
         ↓
    chunk inside one section at a time, so every chunk has exactly one
    section heading, plus the numbers of the paragraphs it covers

Citations: a chunk is cited by its section heading ("section 'Photosynthesis'").
When a document has no headings at all, it is cited by paragraph number
("para. 4" / "paras. 4-6"). Paragraph numbers count every non-empty body
paragraph and every table (a table counts as one paragraph), in reading order.

Safety: .docx is a ZIP of XML. The container is checked before parsing, so a
ZIP bomb is refused without being inflated, and python-docx parses XML with
resolve_entities=False (no XXE / entity expansion). Nothing is written to disk.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field

from app.core.config import settings
from app.services.document_service import ProcessingFailed, _overlap_tail, _split_long, clean_text

MAX_ZIP_ENTRIES = 2000
MAX_COMPRESSION_RATIO = 200
_HEADING_STYLE = re.compile(r"^heading\s*([1-9])$", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?;:,]$")


@dataclass
class DocxBlock:
    """One body paragraph or table, with the heading outline it sits under."""

    text: str
    paragraph_number: int
    heading_path: list[str] = field(default_factory=list)


@dataclass
class DocxContent:
    blocks: list[DocxBlock]
    has_headings: bool


# --------------------------------------------------------------------------- #
# Container checks
# --------------------------------------------------------------------------- #
def check_docx_container(data: bytes) -> None:
    """Refuse corrupt files, ZIP bombs and non-Word ZIPs before parsing. Raises ProcessingFailed."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ProcessingFailed("The Word file is too complex to process.")
            names = {i.filename for i in infos}
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                raise ProcessingFailed("This file is not a valid Word document (.docx).")
            total = 0
            for info in infos:
                total += info.file_size
                if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
                    raise ProcessingFailed("The Word file is too complex to process.")
            if total > settings.MAX_DOCX_UNCOMPRESSED_MB * 1024 * 1024:
                raise ProcessingFailed("The Word file is too large to process.")
    except ProcessingFailed:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError, EOFError):
        raise ProcessingFailed("The Word file is damaged or could not be read.") from None


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #
def _style_heading_level(paragraph) -> int | None:
    """Heading level from the paragraph style (or the style it is based on), or outline level."""
    style = paragraph.style
    depth = 0
    while style is not None and depth < 5:
        name = (style.name or "").strip()
        if name.lower() == "title":
            return 0
        match = _HEADING_STYLE.match(name)
        if match:
            return int(match.group(1))
        style = style.base_style
        depth += 1
    # Explicit outline level on the paragraph (custom styles exported by some editors).
    ppr = paragraph._p.pPr
    if ppr is not None:
        lvl = ppr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}outlineLvl")
        if lvl is not None:
            try:
                value = int(lvl.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val"))
            except (TypeError, ValueError):
                return None
            if 0 <= value <= 8:
                return value + 1
    return None


def _looks_like_bold_heading(paragraph, text: str) -> bool:
    """A short, fully bold line that does not end like a sentence: a heading typed by hand."""
    if len(text) > 80 or "\n" in text or _SENTENCE_END.search(text):
        return False
    runs = [r for r in paragraph.runs if r.text.strip()]
    return bool(runs) and all(r.bold for r in runs)


def _table_text(table) -> str:
    rows = []
    for row in table.rows:
        cells, seen = [], set()
        for cell in row.cells:
            # Merged cells are repeated by python-docx; keep each underlying cell once.
            key = id(cell._tc)
            if key in seen:
                continue
            seen.add(key)
            value = " ".join(cell.text.split())
            if value:
                cells.append(value)
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def extract_docx(data: bytes) -> DocxContent:
    """Ordered body blocks with heading paths. Raises ProcessingFailed with safe messages."""
    check_docx_container(data)
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        document = docx.Document(io.BytesIO(data))
        items = list(document.iter_inner_content())
    except ProcessingFailed:
        raise
    except MemoryError:
        raise ProcessingFailed("The Word file is too complex to process.") from None
    except Exception:  # noqa: BLE001 - parser failures on hostile or corrupt input
        raise ProcessingFailed("The Word file is damaged or could not be read.") from None

    # Pass 1: classify every item as heading(level, text) or body(text).
    styled_heading_found = False
    entries: list[tuple[str, int | None, str, object]] = []  # (kind, level, text, paragraph)
    for item in items:
        if isinstance(item, Paragraph):
            text = clean_text(item.text)
            if not text:
                continue
            level = _style_heading_level(item)
            if level is not None:
                styled_heading_found = True
                entries.append(("heading", level, " ".join(text.split()), item))
            else:
                entries.append(("body", None, text, item))
        elif isinstance(item, Table):
            text = clean_text(_table_text(item))
            if text:
                entries.append(("body", None, text, None))

    # Files without heading styles: treat hand-made bold one-liners as headings.
    if not styled_heading_found:
        entries = [
            ("heading", 9, " ".join(text.split()), p)
            if kind == "body" and p is not None and _looks_like_bold_heading(p, text)
            else (kind, level, text, p)
            for kind, level, text, p in entries
        ]

    # Pass 2: walk the outline.
    blocks: list[DocxBlock] = []
    outline: list[tuple[int, str]] = []  # stack of (level, heading text)
    has_headings = False
    paragraph_number = 0
    total_chars = 0
    for kind, level, text, _ in entries:
        if kind == "heading":
            has_headings = True
            while outline and outline[-1][0] >= level:
                outline.pop()
            outline.append((level, text[:200]))
            continue
        paragraph_number += 1
        total_chars += len(text)
        if total_chars > settings.MAX_EXTRACTED_CHARS:
            raise ProcessingFailed("The document contains too much text to process.")
        blocks.append(DocxBlock(text=text, paragraph_number=paragraph_number, heading_path=[h for _, h in outline]))

    return DocxContent(blocks=blocks, has_headings=has_headings)


# --------------------------------------------------------------------------- #
# Chunking
# --------------------------------------------------------------------------- #
def _chunk_metadata(path: list[str], first: int, last: int, has_headings: bool) -> dict:
    meta: dict = {"paragraph_start": first, "paragraph_end": last}
    if has_headings and path:
        meta["section"] = path[-1]
        meta["heading_path"] = path
    return meta


def chunk_docx(content: DocxContent, chunk_size: int | None = None, chunk_overlap: int | None = None) -> list[dict]:
    """
    Pack paragraphs into ~chunk_size chunks without crossing a section boundary.
    Each chunk's text starts with its heading path, which helps retrieval match a
    question to the right section ("Plant Biology › Photosynthesis").
    """
    size = chunk_size if chunk_size is not None else settings.CHUNK_SIZE
    overlap = min(chunk_overlap if chunk_overlap is not None else settings.CHUNK_OVERLAP, size // 2)

    # Group consecutive blocks that share the same heading path.
    groups: list[tuple[list[str], list[DocxBlock]]] = []
    for block in content.blocks:
        if groups and groups[-1][0] == block.heading_path:
            groups[-1][1].append(block)
        else:
            groups.append((block.heading_path, [block]))

    chunks: list[dict] = []
    for path, blocks in groups:
        prefix = (" › ".join(path) + "\n\n") if content.has_headings and path else ""
        budget = max(size - len(prefix), size // 2)
        pieces: list[tuple[str, int]] = []
        for block in blocks:
            parts = _split_long(block.text, budget) if len(block.text) > budget else [block.text]
            pieces.extend((part, block.paragraph_number) for part in parts)

        current, first, last, has_new = "", None, None, False
        for text, number in pieces:
            if current and len(current) + 2 + len(text) > budget:
                chunks.append({
                    "content": prefix + current,
                    "page_number": None,
                    "metadata": _chunk_metadata(path, first, last, content.has_headings),
                })
                carry = _overlap_tail(current, overlap)
                if carry and len(carry) + 2 + len(text) <= budget:
                    current, first = carry, last
                else:
                    current, first = "", None
                has_new = False
            current = f"{current}\n\n{text}" if current else text
            first = number if first is None else first
            last = number
            has_new = True
            if len(chunks) > settings.MAX_CHUNKS_PER_DOCUMENT:
                raise ProcessingFailed(
                    f"The document is too large to index (more than {settings.MAX_CHUNKS_PER_DOCUMENT} passages)."
                )
        if current and has_new:
            chunks.append({
                "content": prefix + current,
                "page_number": None,
                "metadata": _chunk_metadata(path, first, last, content.has_headings),
            })

    if len(chunks) > settings.MAX_CHUNKS_PER_DOCUMENT:
        raise ProcessingFailed(
            f"The document is too large to index (more than {settings.MAX_CHUNKS_PER_DOCUMENT} passages)."
        )
    for i, chunk in enumerate(chunks):
        chunk["chunk_index"] = i
    return chunks
