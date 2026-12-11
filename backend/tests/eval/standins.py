"""
Deterministic stand-ins for Gemini, used by the OFFLINE run of the evaluation.

They exist so the whole pipeline (real PDF/Word parsing, chunking, citation
metadata, Postgres + pgvector search scoped to the student, the refusal gate,
answer finalisation and Source lines) is checked on every test run without an
API key or network. They are NOT a measure of Gemini's answer quality: the
live run (RUN_LIVE_EVAL=1 + GOOGLE_API_KEY) does that.

- lexical_embedding: stop-word-free, lightly stemmed bag-of-words vector.
- extractive_llm: answers with the single source sentence that shares the most
  content words with the question and cites it as [n]; if no sentence shares
  at least half of the question's content words (max 2 needed) it replies with
  the not-found sentence, like the prompt tells the real model to.
"""
import hashlib
import math
import re

from app.core.config import settings
from app.services.chat_service import NOT_FOUND_ANSWER

# Similarity scale of lexical_embedding, NOT of Gemini: used only in the offline run.
OFFLINE_MIN_RELEVANCE = 0.05

_STOP = set(
    """a an the and or of to in on at for from by with without into onto is are was were be been being do does did
    what which who whom whose why how when where that this these those it its as than then there their they them
    can could should would will may might must not no yes your you i we our us he she his her my me about above
    below up down out over under again further once also only very more most some such each other any all both
    happens happen during""".split()
)


def _stem(word: str) -> str:
    for suffix in ("ations", "ation", "ings", "ing", "ies", "es", "s", "ed", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def content_words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 1]


def lexical_embedding(text: str) -> list[float]:
    dim = settings.EMBEDDING_DIMENSIONS
    vec = [0.0] * dim
    for word in content_words(text):
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if not norm:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


async def embed_texts(texts, task_type):
    return [lexical_embedding(t) for t in texts]


_SOURCE = re.compile(r'<source id="(\d+)"[^>]*>\n(.*?)\n</source>', re.DOTALL)
_QUESTION = re.compile(r"<user_question>\n(.*?)\n</user_question>", re.DOTALL)


async def stream_generate(system_instruction, contents):
    final = contents[-1].parts[0].text
    question = _QUESTION.search(final).group(1)
    q_words = set(content_words(question))
    best, best_score, best_id = None, 0, None
    for source_id, body in _SOURCE.findall(final):
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", body):
            score = len(q_words & set(content_words(sentence)))
            if score > best_score:
                best, best_score, best_id = sentence.strip(), score, source_id
    needed = min(2, max(1, math.ceil(len(q_words) / 2)))
    if best is None or best_score < needed:
        yield NOT_FOUND_ANSWER
        return
    yield f"{best} [{best_id}]"
