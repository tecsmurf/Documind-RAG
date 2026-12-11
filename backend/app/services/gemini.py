"""
Google Gemini gateway (google-genai SDK, server-side only)
==========================================================

All Gemini traffic goes through this module so that:
- the API key stays on the server (it is only read from settings here);
- calls are async (client.aio) and never block the event loop;
- retries/timeouts are configured once (429 and 5xx are retried with backoff);
- provider errors are mapped to GeminiError with a *safe* user message. Raw
  Google error text is logged (it never contains the key) but never returned.

The client is created lazily so the app can boot (health checks, auth, listing)
even when GOOGLE_API_KEY is missing in development.
"""
import logging
import re
from typing import AsyncIterator

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.core.config import settings

logger = logging.getLogger(__name__)

_client: genai.Client | None = None


class GeminiError(Exception):
    """Gemini failure with a message that is safe to show to users.

    retry_after: seconds Google asked us to wait (429 RetryInfo), when known.
    daily: the 429 was a per-day quota, so waiting a minute will not help.
    """

    def __init__(self, kind: str, user_message: str, retry_after: float | None = None, daily: bool = False):
        super().__init__(kind)
        self.kind = kind
        self.user_message = user_message
        self.retry_after = retry_after
        self.daily = daily


_MESSAGES = {
    "not_configured": "The AI service is not configured. Please contact the administrator.",
    "auth": "The AI service rejected our credentials. Please contact the administrator.",
    "quota": "The AI service is busy or out of quota right now. Please try again in a minute.",
    "daily_quota": "The free daily AI quota has been used up. Please try again tomorrow.",
    "model_unavailable": "The AI model is currently unavailable. Please try again later.",
    "timeout": "The AI service took too long to respond. Please try again.",
    "blocked": "The AI service declined to answer this request.",
    "bad_response": "The AI service returned an unexpected response. Please try again.",
    "network": "Could not reach the AI service. Please try again.",
    "unknown": "The AI service failed to process the request. Please try again.",
}


def _error(kind: str, **extra) -> GeminiError:
    return GeminiError(kind, _MESSAGES[kind], **extra)


_RETRY_DELAY = re.compile(r"retry(?:Delay| in)[\"':\s]*([0-9.]+)\s*s", re.IGNORECASE)


def _quota_details(exc: BaseException) -> tuple[float | None, bool]:
    """Pull Google's suggested retry delay and whether a per-day quota was hit."""
    blob = str(exc)
    details = getattr(exc, "details", None)
    if details:
        blob += " " + str(details)
    match = _RETRY_DELAY.search(blob)
    retry_after = None
    if match:
        try:
            retry_after = min(float(match.group(1)), 300.0)
        except ValueError:
            retry_after = None
    daily = bool(re.search(r"per ?day|PerDay", blob))
    return retry_after, daily


def get_client() -> genai.Client:
    global _client
    if not settings.GOOGLE_API_KEY:
        raise _error("not_configured")
    if _client is None:
        _client = genai.Client(
            api_key=settings.GOOGLE_API_KEY,
            http_options=types.HttpOptions(
                timeout=int(settings.GEMINI_TIMEOUT_SECONDS * 1000),
                retry_options=types.HttpRetryOptions(
                    attempts=settings.GEMINI_MAX_RETRIES + 1,
                    initial_delay=1.0,
                    max_delay=20.0,
                    # 429 is handled by the callers (embedding pacing, chat model fallback),
                    # which can wait as long as Google asks instead of a few seconds.
                    http_status_codes=[408, 500, 502, 503, 504],
                ),
            ),
        )
    return _client


def map_exception(exc: BaseException) -> GeminiError:
    """Translate any SDK/network exception into a safe GeminiError and log the details."""
    if isinstance(exc, GeminiError):
        return exc
    kind = "unknown"
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "")
        if code in (401, 403) or "API_KEY" in str(exc) or status == "PERMISSION_DENIED":
            kind = "auth"
        elif code == 400 and "API key" in str(exc):
            kind = "auth"
        elif code == 429 or status == "RESOURCE_EXHAUSTED":
            retry_after, daily = _quota_details(exc)
            logger.warning("Gemini quota error daily=%s retry_after=%s", daily, retry_after)
            return _error("daily_quota" if daily else "quota", retry_after=retry_after, daily=daily)
        elif code == 404:
            kind = "model_unavailable"
        elif code in (408, 504) or status == "DEADLINE_EXCEEDED":
            kind = "timeout"
        elif code and code >= 500:
            kind = "model_unavailable"
        logger.warning("Gemini API error kind=%s code=%s status=%s", kind, code, status)
    elif isinstance(exc, TimeoutError) or type(exc).__name__ in ("ReadTimeout", "ConnectTimeout", "TimeoutException"):
        kind = "timeout"
        logger.warning("Gemini timeout: %s", type(exc).__name__)
    elif type(exc).__name__ in ("ConnectError", "NetworkError", "RemoteProtocolError", "ReadError"):
        kind = "network"
        logger.warning("Gemini network error: %s", type(exc).__name__)
    else:
        logger.exception("Unexpected Gemini error", exc_info=exc)
    return _error(kind)


async def embed_texts(texts: list[str], task_type: str) -> list[list[float]]:
    """Embed a batch of texts. Raises GeminiError. Validates count and dimensions."""
    if not texts:
        return []
    try:
        result = await get_client().aio.models.embed_content(
            model=settings.GEMINI_EMBEDDING_MODEL,
            contents=texts,
            config=types.EmbedContentConfig(task_type=task_type),
        )
    except Exception as exc:  # noqa: BLE001 - mapped to a safe error
        raise map_exception(exc) from exc

    embeddings = getattr(result, "embeddings", None) or []
    if len(embeddings) != len(texts):
        logger.error("Embedding count mismatch: sent %d got %d", len(texts), len(embeddings))
        raise _error("bad_response")
    vectors = []
    for emb in embeddings:
        values = list(getattr(emb, "values", None) or [])
        if len(values) != settings.EMBEDDING_DIMENSIONS:
            logger.error("Embedding has %d dims, expected %d", len(values), settings.EMBEDDING_DIMENSIONS)
            raise _error("bad_response")
        vectors.append(values)
    return vectors


async def stream_generate(system_instruction: str, contents: list[types.Content]) -> AsyncIterator[str]:
    """
    Yield text fragments from the first chat model that works.

    If a model is retired (404) or out of quota (429) *before* it produced any
    text, the next model in GEMINI_FALLBACK_MODELS is tried, so one retired
    model id can never take the whole chat down again.
    """
    models = settings.chat_models
    last: GeminiError | None = None
    for i, model in enumerate(models):
        started = False
        try:
            async for text in _stream_model(model, system_instruction, contents):
                started = True
                yield text
            return
        except GeminiError as exc:
            if started or exc.kind not in ("model_unavailable", "quota", "daily_quota") or i == len(models) - 1:
                raise
            logger.warning("Chat model %s failed (%s); falling back to %s", model, exc.kind, models[i + 1])
            last = exc
    if last:
        raise last


def _thinking_config(model: str) -> types.ThinkingConfig | None:
    """
    Keep "thinking" small: answers are grounded in retrieved text, and thinking
    tokens count against max_output_tokens (too many = cut-off answers).
    """
    if model.startswith("gemini-2.5"):
        return types.ThinkingConfig(thinking_budget=0 if "flash" in model else 512)
    if model.startswith("gemini-3"):
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    return None


async def _stream_model(model: str, system_instruction: str, contents: list[types.Content]) -> AsyncIterator[str]:
    try:
        stream = await get_client().aio.models.generate_content_stream(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.1,
                max_output_tokens=settings.GEMINI_MAX_OUTPUT_TOKENS,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                thinking_config=_thinking_config(model),
            ),
        )
        async for chunk in stream:
            feedback = getattr(chunk, "prompt_feedback", None)
            if feedback is not None and getattr(feedback, "block_reason", None):
                logger.info("Gemini blocked prompt: %s", feedback.block_reason)
                raise _error("blocked")
            text = None
            try:
                text = chunk.text
            except (ValueError, AttributeError):
                text = None
            if text:
                yield text
            for cand in getattr(chunk, "candidates", None) or []:
                reason = str(getattr(cand, "finish_reason", "") or "")
                if any(r in reason for r in ("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "RECITATION")):
                    logger.info("Gemini stopped generation: %s", reason)
                    raise _error("blocked")
    except GeminiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise map_exception(exc) from exc
