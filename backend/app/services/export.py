"""Anki (.apkg via genanki, with audio) and CSV export of a user's cards."""

import asyncio
import csv
import hashlib
import html
import io
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Card, Clip, User
from app.providers.storage import ObjectStorage

CSV_FIELDS = [
    "word",
    "pinyin",
    "definition",
    "sentence",
    "sentence_highlighted",
    "translation",
    "clip_title",
    "timestamp",
    "audio_file",
]
QFMT = '<div class="word">{{Word}}</div><div class="sentence">{{Sentence}}</div>{{Audio}}'
AFMT = (
    '{{FrontSide}}<hr id="answer"><div class="pinyin">{{Pinyin}}</div>'
    '<div>{{Definition}}</div><div class="translation">{{Translation}}</div>'
    '<div class="source">{{Source}}</div>'
)
CARD_CSS = """
.card { font-family: "Noto Sans SC", "PingFang SC", sans-serif; font-size: 22px;
        text-align: center; color: #1f2937; background: #fff; }
.word { font-size: 48px; margin: 12px 0; }
.pinyin { color: #2563eb; font-size: 24px; }
.sentence b { color: #dc2626; }
.translation, .source { color: #6b7280; font-size: 16px; }
"""


def _stable_id(*parts: str) -> int:
    """Anki model/deck ids must be stable 31-bit-ish ints so re-imports update, not duplicate."""
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16) | (1 << 30)


def highlight(sentence: str, start: int, end: int) -> str:
    return (
        html.escape(sentence[:start])
        + "<b>"
        + html.escape(sentence[start:end])
        + "</b>"
        + html.escape(sentence[end:])
    )


def timestamp(ms: int) -> str:
    s = ms // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


def audio_name(card: Card) -> str:
    return f"clipzh-{card.id}.mp3"


class ExportService:
    def __init__(self, session: AsyncSession, storage: ObjectStorage) -> None:
        self.s = session
        self.storage = storage

    async def _cards(self, user: User) -> list[tuple[Card, str | None]]:
        rows = await self.s.execute(
            select(Card, Clip.title)
            .outerjoin(Clip, Card.clip_id == Clip.id)
            .where(Card.user_id == user.id)
            .order_by(Card.created_at)
        )
        return [(c, t) for c, t in rows.all()]

    async def csv_rows(self, user: User) -> AsyncIterator[str]:
        cards = await self._cards(user)
        buf = io.StringIO()
        writer = csv.writer(buf)
        buf.write("﻿")  # BOM so Excel opens UTF-8 Chinese correctly
        writer.writerow(CSV_FIELDS)
        yield buf.getvalue()
        for c, title in cards:
            buf.seek(0)
            buf.truncate()
            writer.writerow(
                [
                    c.word,
                    c.pinyin,
                    c.definition,
                    c.sentence,
                    highlight(c.sentence, c.highlight_start, c.highlight_end),
                    c.translation or "",
                    title or "",
                    timestamp(c.start_ms),
                    audio_name(c) if c.audio_key else "",
                ]
            )
            yield buf.getvalue()

    async def anki(self, user: User, out_dir: Path) -> Path:
        import genanki

        cards = await self._cards(user)
        media: list[str] = []
        for c, _ in cards:
            if c.audio_key:
                dest = out_dir / audio_name(c)
                await self.storage.download_file(c.audio_key, dest)
                media.append(str(dest))

        model = genanki.Model(
            _stable_id("clipzh-model-v1"),
            "Clip to Chinese",
            fields=[
                {"name": "Word"},
                {"name": "Pinyin"},
                {"name": "Definition"},
                {"name": "Sentence"},
                {"name": "Translation"},
                {"name": "Audio"},
                {"name": "Source"},
                {"name": "CardId"},
            ],
            templates=[
                {
                    "name": "Recognition",
                    "qfmt": QFMT,
                    "afmt": AFMT,
                }
            ],
            css=CARD_CSS,
            sort_field_index=0,
        )
        deck = genanki.Deck(_stable_id("clipzh-deck", str(user.id)), "Clip to Chinese")
        for c, title in cards:
            deck.add_note(
                genanki.Note(
                    model=model,
                    fields=[
                        html.escape(c.word),
                        html.escape(c.pinyin),
                        html.escape(c.definition),
                        highlight(c.sentence, c.highlight_start, c.highlight_end),
                        html.escape(c.translation or ""),
                        f"[sound:{audio_name(c)}]" if c.audio_key else "",
                        html.escape(f"{title or 'Deleted clip'} @ {timestamp(c.start_ms)}"),
                        str(c.id),
                    ],
                    guid=genanki.guid_for(str(c.id)),
                )
            )
        path = out_dir / "clip-to-chinese.apkg"
        pkg = genanki.Package(deck, media_files=media)
        await asyncio.to_thread(pkg.write_to_file, str(path))
        return path


def make_export_dir(base: str) -> Path:
    Path(base).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="export-", dir=base))
