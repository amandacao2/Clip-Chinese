"""Sentence translation through the configured LLM provider."""

import json

from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.providers.llm import LlmProvider

log = get_logger(__name__)
BATCH = 20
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


async def translate_lines(llm: LlmProvider, lines: list[str]) -> list[str | None]:
    """Translate in batches; a failed batch yields None for its lines (non-fatal)."""
    out: list[str | None] = []
    for i in range(0, len(lines), BATCH):
        batch = lines[i : i + BATCH]
        user = "\n".join(f"{n}. {text}" for n, text in enumerate(batch, 1))
        result: list[str] | None = None
        for _ in range(2):
            try:
                raw = await llm.complete(SYSTEM, user, json_mode=True, max_tokens=60 * len(batch))
            except UpstreamError as exc:
                log.warning("translation_failed", error=str(exc))
                break
            result = _parse(raw, len(batch))
            if result is not None:
                break
        out.extend(result if result is not None else [None] * len(batch))
    return out
