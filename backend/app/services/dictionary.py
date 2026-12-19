"""Definitions for words, with sensible fallbacks for out-of-dictionary tokens."""

from app.models import DictionaryEntry
from app.repositories.dictionary import DictionaryRepository

_SKIP_PREFIXES = ("variant of", "old variant of", "surname ", "see ", "used in ")


def best_definition(word: str, pinyin: str, entries: list[DictionaryEntry]) -> str:
    """Prefer the entry whose pinyin matches the context pinyin; skip variant/surname
    stubs; return up to three senses joined by '; '."""
    if not entries:
        return ""
    target = pinyin.replace(" ", "").lower()
    ranked = sorted(
        entries,
        key=lambda e: (
            e.pinyin.replace(" ", "").lower() != target,
            e.simplified != e.simplified.lower() and e.pinyin[:1].isupper(),  # proper nouns last
            e.id,
        ),
    )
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


async def definitions_for(repo: DictionaryRepository, words: dict[str, str]) -> dict[str, str]:
    """`words` maps word -> context pinyin. Unknown multi-character words fall back to a
    character-by-character gloss."""
    entries = await repo.lookup_many(set(words))
    missing = {w for w in words if w not in entries and len(w) > 1}
    chars = await repo.lookup_many({c for w in missing for c in w}) if missing else {}
    out: dict[str, str] = {}
    for w, pin in words.items():
        if w in entries:
            out[w] = best_definition(w, pin, entries[w])
        elif w in missing:
            parts = [
                f"{c}: {best_definition(c, '', chars[c]).split(';')[0]}" for c in w if c in chars
            ]
            out[w] = " + ".join(parts)
        else:
            out[w] = ""
    return out
