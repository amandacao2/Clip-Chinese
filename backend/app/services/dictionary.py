"""Word translations from CC-CEDICT.

The dictionary is a compressed file that ships with the app and is only read while a clip
is being analysed. Nothing is copied into Postgres except the translations of words that
occur in a clip, which are stored on that clip's tokens.
"""

import gzip
import importlib.resources
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from app.services.pinyin_util import numbered_to_marks

CEDICT_LINE = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]*)\]\s+/(.*)/\s*$")
_SKIP_PREFIXES = ("variant of", "old variant of", "surname ", "see ", "used in ")


@dataclass(frozen=True)
class Entry:
    word: str
    pinyin: str
    definitions: list[str]


def _matches(lines: Iterable[str]) -> Iterator[re.Match[str]]:
    for line in lines:
        if line.startswith("#"):
            continue
        m = CEDICT_LINE.match(line.strip())
        if m:
            yield m


class Dictionary:
    """Streams the CC-CEDICT file (a fraction of a second) instead of holding ~120k entries
    in memory: lookups happen once per analysed clip."""

    def __init__(self, path: str | None = None) -> None:
        # CC-CEDICT (CC BY-SA 4.0) as shipped in the pycccedict wheel; no network needed.
        bundled = importlib.resources.files("pycccedict") / "data"
        self.path = Path(path or str(bundled / "cedict_1_0_ts_utf-8_mdbg.txt.gz"))

    def _lines(self) -> Iterator[str]:
        opener = gzip.open if self.path.suffix == ".gz" else open
        with opener(self.path, "rt", encoding="utf-8") as fh:
            yield from fh

    def headwords(self) -> set[str]:
        return {m[2] for m in _matches(self._lines())}

    def lookup(self, words: set[str]) -> dict[str, list[Entry]]:
        out: dict[str, list[Entry]] = {}
        if not words:
            return out
        for m in _matches(self._lines()):
            if m[2] in words:
                defs = [d for d in m[4].split("/") if d]
                out.setdefault(m[2], []).append(Entry(m[2], numbered_to_marks(m[3]), defs))
        return out

    def translate(self, words: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
        """Translations for (word, pinyin in context) pairs. Multi-character words without an
        entry fall back to a character-by-character gloss."""
        wanted = {w for w, _ in words}
        entries = self.lookup(wanted | {c for w in wanted for c in w})
        return {(w, pin): _translate(w, pin, entries) for w, pin in words}


def _translate(word: str, pinyin: str, entries: dict[str, list[Entry]]) -> str:
    if word in entries:
        return best_definition(word, pinyin, entries[word])
    if len(word) == 1:
        return ""
    return " + ".join(
        f"{c}: {best_definition(c, '', entries[c]).split(';')[0]}" for c in word if c in entries
    )


def best_definition(word: str, pinyin: str, entries: list[Entry]) -> str:
    """Prefer the entry whose pinyin matches the context pinyin; skip variant/surname
    stubs; return up to three senses joined by '; '."""
    if not entries:
        return ""
    target = pinyin.replace(" ", "").lower()
    # Stable sort: dictionary order breaks ties.
    ranked = sorted(entries, key=lambda e: e.pinyin.replace(" ", "").lower() != target)
    senses: list[str] = []
    for e in ranked:
        for d in e.definitions:
            if d.lower().startswith(_SKIP_PREFIXES) or d.startswith("CL:"):
                continue
            if d not in senses:
                senses.append(d)
            if len(senses) >= 3:
                return "; ".join(senses)
        if senses:
            break
    return "; ".join(senses) or "; ".join(ranked[0].definitions[:2])
