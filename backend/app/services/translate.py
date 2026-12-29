"""Sentence translation through the configured LLM provider."""

import json

from app.core.logging import get_logger
from app.providers.llm import LlmProvider

log = get_logger(__name__)
BATCH = 8  # small, so that lines appear early and little is lost when the LLM fails
SYSTEM = (
    "TRANSLATE. You translate Mandarin Chinese subtitle lines from short videos into "
    "natural, concise English. Keep slang and tone; do not explain. Lines are numbered and "
    "belong to one conversation, so use context. Reply with JSON only: "
    '{"translations": ["...", ...]} with exactly one string per input line, in order.'
)


def _parse(raw: str, expected: int) -> list[str] | None:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    items = data.get("translations") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != expected:
        return None
    return [str(x).strip() for x in items]


async def _ask(llm: LlmProvider, lines: list[str]) -> list[str] | None:
    user = "\n".join(f"{n}. {text}" for n, text in enumerate(lines, 1))
    raw = await llm.complete(SYSTEM, user, json_mode=True, max_tokens=60 * len(lines))
    return _parse(raw, len(lines))


async def translate_batch(llm: LlmProvider, lines: list[str]) -> list[str]:
    """Translate up to BATCH lines that follow each other.

    Small models sometimes merge or skip lines; those batches are translated line by line, and
    a line that still gets no usable answer is "". Raises UpstreamError if the LLM is down.
    """
    result = await _ask(llm, lines)
    if result is not None:
        return result
    log.warning("translation_unparsed", lines=len(lines))
    out: list[str] = []
    for line in lines:
        single = await _ask(llm, [line])
        out.append(single[0] if single else "")
    return out
