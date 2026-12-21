"""Character error rate and retrieval metrics."""

import re
from functools import lru_cache

from opencc import OpenCC

_NON_HAN_ALNUM = re.compile(r"[^\w]|_", re.UNICODE)


@lru_cache(maxsize=1)
def _t2s() -> OpenCC:
    return OpenCC("t2s")


def normalize(text: str) -> str:
    """Compare content only: simplified script, no punctuation, spacing or case."""
    return _NON_HAN_ALNUM.sub("", _t2s().convert(text)).lower()


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer_counts(reference: str, hypothesis: str) -> tuple[int, int]:
    """(edits, reference length) after normalisation, for corpus-level CER."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    return edit_distance(ref, hyp), len(ref)


def cer(reference: str, hypothesis: str) -> float:
    edits, n = cer_counts(reference, hypothesis)
    return edits / n if n else float(bool(normalize(hypothesis)))


def hit_at_k(expected: list[str], retrieved: list[str], k: int) -> bool:
    return any(slug in expected for slug in retrieved[:k])


def reciprocal_rank(expected: list[str], retrieved: list[str]) -> float:
    for i, slug in enumerate(retrieved, 1):
        if slug in expected:
            return 1.0 / i
    return 0.0
