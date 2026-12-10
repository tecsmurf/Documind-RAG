"""
Citation labels, built only from stored metadata (never from model output)
==========================================================================

    PDF  → "Biology_Notes.pdf, p. 12"
    DOCX → "Chapter3.docx, section 'Photosynthesis'"
    DOCX without headings → "Essay.docx, para. 4" / "Essay.docx, paras. 4-6"
    TXT/MD → "notes.txt"

The language model only chooses WHICH retrieved passages it used (by their
[n] number). The file name, page and section text always come from the
database, so a citation can never point at a page or section that does not exist.
"""


def chunk_metadata(filename: str, page_number: int | None, extra: dict | None = None) -> dict:
    """Metadata stored on every chunk: file name, page (PDF) or section/paragraphs (Word)."""
    meta: dict = {"filename": filename}
    if page_number is not None:
        meta["page"] = page_number
    for key in ("section", "heading_path", "paragraph_start", "paragraph_end"):
        if extra and extra.get(key) is not None:
            meta[key] = extra[key]
    meta["citation"] = citation_label(filename, page_number, meta)
    return meta


def location_label(page_number: int | None, meta: dict | None) -> str:
    meta = meta or {}
    if page_number:
        return f"p. {page_number}"
    if meta.get("section"):
        return f"section '{meta['section']}'"
    start, end = meta.get("paragraph_start"), meta.get("paragraph_end")
    if start and end and end != start:
        return f"paras. {start}-{end}"
    if start:
        return f"para. {start}"
    return ""


def citation_label(filename: str, page_number: int | None, meta: dict | None) -> str:
    where = location_label(page_number, meta)
    return f"{filename}, {where}" if where else filename
