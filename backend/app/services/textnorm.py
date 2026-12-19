"""Chinese text normalisation helpers."""

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_PUNCT_CHARS = "，。！？、；：,.!?;:…—~～·「」『』（）()《》“”\"' "
PUNCT_RE = re.compile(f"[{re.escape(_PUNCT_CHARS)}]")
SENTENCE_END = "。！？!?…"


@lru_cache(maxsize=4)
def _cc(config: str) -> Any:
    import opencc

    return opencc.OpenCC(config)


def to_simplified(text: str) -> str:
    return str(_cc("t2s").convert(text))


def to_traditional(text: str) -> str:
    # Character-level conversion keeps string length (and therefore token offsets) stable.
    return str(_cc("s2t").convert(text))


def normalize(text: str) -> str:
    """NFKC (full-width ASCII → half-width), collapse whitespace, Simplified script."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(",", "，").replace("?", "？").replace("!", "！")
    text = re.sub(r"\s+", " ", text).strip()
    return to_simplified(text)


def strip_punct(text: str) -> str:
    return PUNCT_RE.sub("", text)


def cjk_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if CJK_RE.match(c)) / len(chars)


def similarity(a: str, b: str) -> float:
    """Character similarity in [0, 1] ignoring punctuation and script."""
    a, b = strip_punct(to_simplified(a)), strip_punct(to_simplified(b))
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate after punctuation/script normalisation."""
    ref = strip_punct(normalize(reference))
    hyp = strip_punct(normalize(hypothesis))
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)
