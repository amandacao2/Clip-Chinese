"""Pinyin helpers: numbered (CC-CEDICT) to tone marks, and context-aware word pinyin."""

import re
from functools import lru_cache

_TONE_MARKS = {
    "a": "āáǎàa",
    "e": "ēéěèe",
    "i": "īíǐìi",
    "o": "ōóǒòo",
    "u": "ūúǔùu",
    "ü": "ǖǘǚǜü",
}
_SYL_RE = re.compile(r"^([a-zü:]+?)([1-5])$", re.IGNORECASE)


def _mark(syllable: str) -> str:
    m = _SYL_RE.match(syllable)
    if not m:
        return syllable.replace("u:", "ü").replace("U:", "Ü")
    body, tone = m.group(1).replace("u:", "ü").replace("U:", "Ü"), int(m.group(2))
    if tone == 5:
        return body
    lower = body.lower()
    # Placement rules: a/e take the mark; in "ou" the o does; otherwise the last vowel.
    if "a" in lower:
        idx = lower.index("a")
    elif "e" in lower:
        idx = lower.index("e")
    elif "ou" in lower:
        idx = lower.index("o")
    else:
        idx = max((i for i, c in enumerate(lower) if c in "iouü"), default=-1)
    if idx < 0:
        return body
    ch = lower[idx]
    marked = _TONE_MARKS[ch][tone - 1]
    if body[idx].isupper():
        marked = marked.upper()
    return body[:idx] + marked + body[idx + 1 :]


def numbered_to_marks(pinyin: str) -> str:
    return " ".join(_mark(s) for s in pinyin.split())


@lru_cache(maxsize=50_000)
def word_pinyin(word: str) -> str:
    """Tone-marked pinyin for a segmented word; pypinyin's phrase table disambiguates
    polyphones within the word (银行 → yín háng, 行走 → xíng zǒu)."""
    from pypinyin import Style, pinyin

    syllables = [s[0] for s in pinyin(word, style=Style.TONE, errors="ignore") if s]
    return " ".join(syllables)


def sentence_pinyin(words: list[str]) -> list[str]:
    """Pinyin per word, applying the 不/一 tone-sandhi pypinyin leaves out at word level."""
    from pypinyin import Style, pinyin

    out: list[str] = []
    for i, w in enumerate(words):
        if w in {"不", "一"} and i + 1 < len(words):
            nxt = pinyin(words[i + 1][:1], style=Style.TONE3, errors="ignore")
            tone = nxt[0][0][-1] if nxt and nxt[0] and nxt[0][0][-1].isdigit() else ""
            if w == "不":
                out.append("bú" if tone == "4" else "bù")
            else:
                out.append("yí" if tone == "4" else ("yì" if tone in {"1", "2", "3"} else "yī"))
            continue
        out.append(word_pinyin(w))
    return out
