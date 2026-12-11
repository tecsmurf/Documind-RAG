"""
Document ingestion pipeline
===========================

    processing/uploading → extracting → chunking → embedding → indexing → ready
                    └──────────── any failure ───────────────→ error

The upload request only validates the file and creates the `processing` row;
the pipeline runs in a background task with its own DB sessions so a slow
Gemini call never ties up the HTTP request.

Integrity rules:
- Chunks and their embeddings are written in ONE transaction together with
  status=ready. If anything fails before that, no chunk rows exist.
- Every failure sets status=error with a safe, user-facing message (never a
  raw exception string).
- Bounded by MAX_CONCURRENT_INGESTIONS and PROCESSING_TIMEOUT_SECONDS.
- A running pipeline touches updated_at every HEARTBEAT_SECONDS (also while it
  waits out Gemini quota), so a document whose heartbeat stopped for
  STALE_AFTER_SECONDS was orphaned by a restart and is reaped to `error`
  (reap_stale_documents) within minutes instead of after the full timeout.
- processing_progress (0-100) is real: it advances per embedded batch.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update

from app.core.config import settings
from app.database.connection import async_session
from app.models import Chunk, Document
from app.models.models import DocumentStatus, ProcessingStage
from app.services.citations import chunk_metadata
from app.services.document_service import ProcessingFailed, chunk_pages, extract_pages
from app.services.docx_service import chunk_docx, extract_docx
from app.services.embedding_service import get_document_embeddings
from app.services.gemini import GeminiError

logger = logging.getLogger(__name__)

GENERIC_FAILURE = "Document processing failed. Try uploading the document again."
STALE_MESSAGE = "Processing was interrupted. Try uploading the document again."

HEARTBEAT_SECONDS = 30.0
STALE_AFTER_SECONDS = 300.0

# Rough share of total time per stage, for a single progress number.
_PROGRESS = {
    ProcessingStage.UPLOADING: 2,
    ProcessingStage.EXTRACTING: 5,
    ProcessingStage.CHUNKING: 12,
    ProcessingStage.EMBEDDING: 15,  # embedding moves 15 → 95
    ProcessingStage.INDEXING: 96,
}

_semaphore: asyncio.Semaphore | None = None
_tasks: set[asyncio.Task] = set()


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_INGESTIONS)
    return _semaphore


def schedule_ingestion(document_id: int, data: bytes, file_type: str) -> asyncio.Task:
    task = asyncio.create_task(process_document(document_id, data, file_type), name=f"ingest-{document_id}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def wait_for_ingestions() -> None:
    """Used by tests and graceful shutdown."""
    if _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def _set_stage(document_id: int, stage: str, **fields) -> bool:
    """Commit a progress update. Returns False if the document was deleted meanwhile."""
    async with async_session() as db:
        result = await db.execute(
            update(Document)
            .where(Document.id == document_id, Document.status == DocumentStatus.PROCESSING)
            .values(
                processing_stage=stage,
                processing_progress=fields.pop("progress", _PROGRESS.get(stage)),
                updated_at=datetime.now(timezone.utc),
                **fields,
            )
        )
        await db.commit()
        return result.rowcount > 0


async def _touch(document_id: int, **fields) -> None:
    async with async_session() as db:
        await db.execute(
            update(Document)
            .where(Document.id == document_id, Document.status == DocumentStatus.PROCESSING)
            .values(updated_at=datetime.now(timezone.utc), **fields)
        )
        await db.commit()


async def _heartbeat(document_id: int) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            await _touch(document_id)
        except Exception:  # noqa: BLE001 - a missed heartbeat is not fatal
            logger.warning("Heartbeat failed for document %s", document_id, exc_info=True)


async def _mark_error(document_id: int, message: str) -> None:
    try:
        async with async_session() as db:
            await db.execute(delete(Chunk).where(Chunk.document_id == document_id))
            await db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(
                    status=DocumentStatus.ERROR,
                    error_message=message,
                    total_chunks=0,
                    updated_at=datetime.now(timezone.utc),
                )
            )
            await db.commit()
    except Exception:
        logger.exception("Could not mark document %s as error", document_id)


async def process_document(document_id: int, data: bytes, file_type: str) -> None:
    heartbeat = asyncio.create_task(_heartbeat(document_id))
    try:
        async with asyncio.timeout(settings.PROCESSING_TIMEOUT_SECONDS):
            async with _get_semaphore():
                await _run_pipeline(document_id, data, file_type)
    except ProcessingFailed as exc:
        await _mark_error(document_id, exc.message)
    except GeminiError as exc:
        logger.warning("Embedding failed for document %s: %s", document_id, exc.kind)
        await _mark_error(document_id, _embedding_failure_message(exc))
    except TimeoutError:
        await _mark_error(document_id, "Processing took too long. Try a smaller document.")
    except asyncio.CancelledError:
        await _mark_error(document_id, STALE_MESSAGE)
        raise
    except Exception:
        logger.exception("Unexpected ingestion failure for document %s", document_id)
        await _mark_error(document_id, GENERIC_FAILURE)
    finally:
        heartbeat.cancel()


def _embedding_failure_message(exc: GeminiError) -> str:
    if exc.kind == "daily_quota":
        return "The free daily AI quota has been used up, so this document could not be indexed. Try again tomorrow."
    if exc.kind == "quota":
        return (
            "The AI service stayed over its rate limit while indexing this document. "
            "Wait a few minutes and retry, or upload a smaller document."
        )
    return f"Could not create embeddings. {exc.user_message}"


async def _run_pipeline(document_id: int, data: bytes, file_type: str) -> None:
    if not await _set_stage(document_id, ProcessingStage.EXTRACTING):
        return
    # Parsing is CPU-bound; keep it off the event loop.
    if file_type == "docx":
        # Word: chunks follow the heading outline and carry section / paragraph metadata.
        content = await asyncio.to_thread(extract_docx, data)
        if not await _set_stage(document_id, ProcessingStage.CHUNKING):
            return
        chunks = await asyncio.to_thread(chunk_docx, content)
        del content
    else:
        pages = await asyncio.to_thread(extract_pages, data, file_type)
        page_count = sum(1 for p in pages if p.page_number is not None) or None

        if not await _set_stage(document_id, ProcessingStage.CHUNKING, page_count=page_count):
            return
        chunks = await asyncio.to_thread(chunk_pages, pages)
        del pages
    if not chunks:
        if file_type == "pdf":
            raise ProcessingFailed("No readable text found. Scanned (image-only) PDFs are not supported.")
        raise ProcessingFailed("No readable text found in the document.")

    if not await _set_stage(document_id, ProcessingStage.EMBEDDING):
        return
    async def on_progress(done: int, total: int) -> None:
        await _touch(document_id, processing_progress=15 + int(80 * done / max(total, 1)))

    vectors = await get_document_embeddings([c["content"] for c in chunks], on_progress=on_progress)
    if len(vectors) != len(chunks):  # defensive: never store chunks without embeddings
        raise ProcessingFailed(GENERIC_FAILURE)

    if not await _set_stage(document_id, ProcessingStage.INDEXING):
        return
    async with async_session() as db:
        async with db.begin():
            doc = (
                await db.execute(select(Document).where(Document.id == document_id).with_for_update())
            ).scalar_one_or_none()
            if doc is None or doc.status != DocumentStatus.PROCESSING:
                return  # deleted (or reaped) while we were working
            await db.execute(delete(Chunk).where(Chunk.document_id == document_id))
            db.add_all(
                Chunk(
                    document_id=document_id,
                    content=c["content"],
                    chunk_index=c["chunk_index"],
                    page_number=c["page_number"],
                    # Citation metadata on every chunk: file name + page (PDF) or section (Word).
                    chunk_metadata=chunk_metadata(doc.filename, c["page_number"], c.get("metadata")),
                    embedding=v,
                )
                for c, v in zip(chunks, vectors)
            )
            doc.total_chunks = len(chunks)
            doc.status = DocumentStatus.READY
            doc.processing_stage = ProcessingStage.READY
            doc.processing_progress = 100
            doc.error_message = None
            doc.updated_at = datetime.now(timezone.utc)
    logger.info("Document %s ready with %d chunks", document_id, len(chunks))


async def reap_stale_documents(user_id: int | None = None) -> int:
    """Mark documents whose pipeline stopped heartbeating (e.g. after a restart) as error."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=STALE_AFTER_SECONDS)
    stmt = (
        update(Document)
        .where(Document.status == DocumentStatus.PROCESSING, Document.updated_at < cutoff)
        .values(status=DocumentStatus.ERROR, error_message=STALE_MESSAGE, updated_at=datetime.now(timezone.utc))
    )
    if user_id is not None:
        stmt = stmt.where(Document.user_id == user_id)
    async with async_session() as db:
        result = await db.execute(stmt)
        await db.commit()
        return result.rowcount or 0
