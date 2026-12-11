"""
LLM gateway — the ONE function the rest of the app calls to generate an answer
==============================================================================

    generate_answer(system_prompt, messages) → async stream of text fragments

`messages` is provider-neutral: [{"role": "user" | "assistant", "content": str}, ...],
always starting with a user turn and ending with the user turn that holds the
retrieved passages and the question.

The provider is chosen by the LLM_PROVIDER environment variable. Gemini
(google-genai) is built in and is the default. To try another model vendor,
write one adapter with the same signature and register it, e.g.

    async def _my_provider(system_prompt, messages):
        async for text in my_sdk_stream(system=system_prompt, messages=messages):
            yield text
    register_provider("myvendor", _my_provider)

then set LLM_PROVIDER=myvendor. Adapters must raise LLMError (with a message
that is safe to show to users) on failure. API keys come from environment
variables only. Nothing else in the app changes: retrieval, the refusal gate,
citations and the answer format are provider-independent.
"""
from typing import AsyncIterator, Callable

from app.core.config import settings

Messages = list[dict]
Provider = Callable[[str, Messages], AsyncIterator[str]]


class LLMError(Exception):
    """Generation failure with a message that is safe to show to users."""

    def __init__(self, kind: str, user_message: str):
        super().__init__(kind)
        self.kind = kind
        self.user_message = user_message


_PROVIDERS: dict[str, Provider] = {}


def register_provider(name: str, provider: Provider) -> None:
    _PROVIDERS[name.strip().lower()] = provider


def available_providers() -> list[str]:
    return sorted(_PROVIDERS)


async def generate_answer(system_prompt: str, messages: Messages) -> AsyncIterator[str]:
    """Stream the answer from the configured provider. Raises LLMError."""
    provider = _PROVIDERS.get(settings.LLM_PROVIDER.strip().lower())
    if provider is None:
        raise LLMError("not_configured", "The AI service is not configured. Please contact the administrator.")
    async for text in provider(system_prompt, messages):
        yield text


# --------------------------------------------------------------------------- #
# Built-in adapter: Google Gemini (google-genai SDK)
# --------------------------------------------------------------------------- #
async def _gemini_provider(system_prompt: str, messages: Messages) -> AsyncIterator[str]:
    from google.genai import types

    from app.services import gemini  # looked up at call time so tests can swap it

    contents = [
        types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
        for m in messages
    ]
    async for text in gemini.stream_generate(system_prompt, contents):
        yield text


register_provider("gemini", _gemini_provider)

__all__ = ["LLMError", "Messages", "generate_answer", "register_provider", "available_providers"]
