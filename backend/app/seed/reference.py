"""Load CC-CEDICT and the HSK 3.0 word list into Postgres."""

import gzip
import importlib.resources
import json
import re
from collections.abc import Iterator
from pathlib import Path

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import DictionaryEntry, HskWord
from app.services.pinyin_util import numbered_to_marks

log = get_logger(__name__)

CEDICT_LINE = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]*)\]\s+/(.*)/\s*$")
# HSK 3.0 (2021) bands 1-6 plus the combined 7-9 band, stored as level 7.
HSK_URL = (
    "https://raw.githubusercontent.com/drkameleon/complete-hsk-vocabulary/main/complete.min.json"
)


def bundled_cedict() -> Path:
    """CC-CEDICT (CC BY-SA 4.0) as shipped in the pycccedict wheel; no network needed."""
    res = importlib.resources.files("pycccedict") / "data" / "cedict_1_0_ts_utf-8_mdbg.txt.gz"
    return Path(str(res))


def parse_cedict(lines: Iterator[str]) -> Iterator[tuple[str, str, str, list[str]]]:
    for line in lines:
        if not line or line.startswith("#"):
            continue
        m = CEDICT_LINE.match(line.strip())
        if not m:
            continue
        trad, simp, pin, defs = m.groups()
        definitions = [d for d in defs.split("/") if d]
        yield simp, trad, numbered_to_marks(pin), definitions


async def load_cedict(session: AsyncSession, path: Path | None = None, force: bool = False) -> int:
    existing = (await session.execute(select(func.count()).select_from(DictionaryEntry))).scalar()
    if existing and not force:
        log.info("cedict_already_loaded", entries=existing)
        return int(existing)
    src = path or bundled_cedict()
    opener = gzip.open if src.suffix == ".gz" else open
    with opener(src, "rt", encoding="utf-8") as fh:
        rows = [
            (i + 1, simp, trad, pin, json.dumps(defs, ensure_ascii=False))
            for i, (simp, trad, pin, defs) in enumerate(parse_cedict(fh))
        ]
    await session.execute(text("TRUNCATE dictionary_entries"))
    conn = await session.connection()
    raw = await conn.get_raw_connection()
    driver = raw.driver_connection
    assert driver is not None
    await driver.copy_records_to_table(
        "dictionary_entries",
        records=rows,
        columns=["id", "simplified", "traditional", "pinyin", "definitions"],
    )
    await session.commit()
    log.info("cedict_loaded", entries=len(rows))
    return len(rows)


def parse_hsk(data: list[dict[str, object]]) -> dict[str, tuple[int, str]]:
    """Map word -> (lowest HSK 3.0 level, pinyin) from the complete-hsk-vocabulary JSON."""
    out: dict[str, tuple[int, str]] = {}
    for entry in data:
        word = str(entry.get("s") or entry.get("simplified") or "")
        levels = entry.get("l") or entry.get("level") or []
        new: list[int] = []
        for lv in levels:  # type: ignore[attr-defined]
            tag = str(lv).removeprefix("new-").removeprefix("n")
            if str(lv).startswith("n") and tag.isdigit():
                new.append(int(tag))
        if not word or not new:
            continue
        forms = entry.get("f") or entry.get("forms") or []
        pin = ""
        if forms:
            first = forms[0]  # type: ignore[index]
            pin = str((first.get("i") or first.get("transcriptions") or {}).get("y", ""))
        level = min(new)
        if word not in out or level < out[word][0]:
            out[word] = (level, pin)
    return out


async def fetch_hsk(cache_dir: Path, url: str = HSK_URL) -> list[dict[str, object]]:
    cache = cache_dir / "hsk_complete.min.json"
    if not cache.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            cache.write_bytes(resp.content)
    data: list[dict[str, object]] = json.loads(cache.read_text(encoding="utf-8"))
    return data


async def load_hsk(session: AsyncSession, words: dict[str, tuple[int, str]]) -> int:
    await session.execute(text("TRUNCATE hsk_words"))
    session.add_all(HskWord(word=w, level=lv, pinyin=p) for w, (lv, p) in words.items())
    await session.commit()
    log.info("hsk_loaded", words=len(words))
    return len(words)
