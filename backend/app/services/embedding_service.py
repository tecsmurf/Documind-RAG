"""
Embedding service — text → 3072-dim vectors with gemini-embedding-001
=====================================================================

Documents are embedded with task type RETRIEVAL_DOCUMENT and questions with
RETRIEVAL_QUERY, which is how Gemini expects asymmetric search to be done.

Why the pacing
--------------
The Gemini free tier counts *every text in a batch* against the per-minute
request and token quotas. Sending a 40-page PDF as fast as possible used to
hit 429 within seconds, the SDK gave up after a few short retries, and the
upload failed with "out of quota". Now:

- a process-wide limiter keeps us under EMBEDDING_REQUESTS_PER_MINUTE and
  EMBEDDING_TOKENS_PER_MINUTE (shared by uploads and chat questions);
- a 429 is waited out (Google's suggested delay, or exponential backoff) for up
  to EMBEDDING_MAX_RATE_LIMIT_WAIT_SECONDS per batch;
- a per-day quota error fails at once with a clear message;
- progress is reported after every batch so the UI shows real progress.

Any failure raises GeminiError, and the caller marks the document as `error`
without storing partial embeddings.
"""
import asyncio
import logging
import time
from collections import deque
from typing import Awaitable, Callable

from app.core.config import settings
from app.services import gemini
from app.services.gemini import GeminiError

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], Awaitable[None]]

# Gemini counts ~4 characters per token for English; overestimate slightly.
_CHARS_PER_TOKEN = 3.5
_WINDOW = 60.0


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


class RateLimiter:
    """Sliding one-minute window over (requests, tokens). Async and process-wide."""

    def __init__(self, rpm: int, tpm: int, clock: Callable[[], float] = time.monotonic):
        self.rpm = rpm
        self.tpm = tpm
        self._clock = clock
        self._events: deque[tuple[float, int, int]] = deque()
        self._lock = asyncio.Lock()

    def _prune(self, now: float) -> None:
        while self._events and now - self._events[0][0] >= _WINDOW:
            self._events.popleft()

    def _wait_needed(self, requests: int, tokens: int, now: float) -> float:
        self._prune(now)
        used_r = sum(e[1] for e in self._events)
        used_t = sum(e[2] for e in self._events)
        if used_r + requests <= self.rpm and used_t + tokens <= self.tpm:
            return 0.0
        # Wait until enough old events leave the window.
        freed_r, freed_t = 0, 0
        for ts, r, t in self._events:
            freed_r += r
            freed_t += t
            if used_r - freed_r + requests <= self.rpm and used_t - freed_t + tokens <= self.tpm:
                return max(0.05, ts + _WINDOW - now)
        return _WINDOW

    def record(self, requests: int, tokens: int) -> None:
        """Count usage without waiting (chat questions must not queue behind an upload)."""
        self._events.append((self._clock(), requests, tokens))

    async def acquire(self, requests: int, tokens: int) -> None:
        # A single batch bigger than the whole budget is clamped so it can still run.
        requests = min(requests, self.rpm)
        tokens = min(tokens, self.tpm)
        async with self._lock:
            while True:
                wait = self._wait_needed(requests, tokens, self._clock())
                if wait <= 0:
                    self._events.append((self._clock(), requests, tokens))
                    return
                await asyncio.sleep(wait)


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(settings.EMBEDDING_REQUESTS_PER_MINUTE, settings.EMBEDDING_TOKENS_PER_MINUTE)
    return _limiter


def reset_limiter() -> None:
    """Tests only."""
    global _limiter
    _limiter = None


async def _embed_with_retry(texts: list[str], task_type: str, max_wait: float, pace: bool = True) -> list[list[float]]:
    waited = 0.0
    attempt = 0
    tokens = sum(estimate_tokens(t) for t in texts)
    while True:
        if pace:
            await get_limiter().acquire(len(texts), tokens)
        else:
            get_limiter().record(len(texts), tokens)
        try:
            return await gemini.embed_texts(texts, task_type=task_type)
        except GeminiError as exc:
            if exc.kind != "quota" or exc.daily:
                raise
            attempt += 1
            delay = exc.retry_after if exc.retry_after else min(60.0, 5.0 * 2 ** (attempt - 1))
            if waited + delay > max_wait:
                raise
            logger.info("Embedding quota hit; waiting %.0fs (attempt %d)", delay, attempt)
            await asyncio.sleep(delay)
            waited += delay


async def get_query_embedding(text: str) -> list[float]:
    vectors = await _embed_with_retry([text], task_type="RETRIEVAL_QUERY", max_wait=15.0, pace=False)
    return vectors[0]


async def get_document_embeddings(texts: list[str], on_progress: ProgressCallback | None = None) -> list[list[float]]:
    vectors: list[list[float]] = []
    size = settings.EMBEDDING_BATCH_SIZE
    for i in range(0, len(texts), size):
        vectors.extend(
            await _embed_with_retry(
                texts[i : i + size],
                task_type="RETRIEVAL_DOCUMENT",
                max_wait=settings.EMBEDDING_MAX_RATE_LIMIT_WAIT_SECONDS,
            )
        )
        if on_progress is not None:
            await on_progress(len(vectors), len(texts))
    return vectors
