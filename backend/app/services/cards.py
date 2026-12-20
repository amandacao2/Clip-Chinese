"""Flashcards: creation (with audio snippets), listing, reviews and deletion."""

import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.logging import get_logger
from app.core.pagination import decode_cursor, encode_cursor
from app.models import Card, Clip, ReviewLog, Segment, User, Vocab, VocabState
from app.providers.storage import ObjectStorage
from app.repositories.dictionary import DictionaryRepository
from app.schemas.cards import CardCreate, CardOut, DueCard, DueOut
from app.services import srs
from app.services.dictionary import definitions_for
from app.services.media import MediaError, cut_audio

log = get_logger(__name__)
PAD_MS = 300


def card_audio_key(user_id: uuid.UUID, card_id: uuid.UUID) -> str:
    return f"users/{user_id}/cards/{card_id}.mp3"


@dataclass
class ReviewResult:
    card: Card
    rating: int


class CardService:
    def __init__(self, session: AsyncSession, settings: Settings, storage: ObjectStorage) -> None:
        self.s = session
        self.settings = settings
        self.storage = storage
        self.sched = srs.scheduler()

    def out(self, c: Card) -> CardOut:
        return CardOut(
            id=c.id,
            word=c.word,
            pinyin=c.pinyin,
            definition=c.definition,
            sentence=c.sentence,
            highlight_start=c.highlight_start,
            highlight_end=c.highlight_end,
            translation=c.translation,
            clip_id=c.clip_id,
            segment_id=c.segment_id,
            start_ms=c.start_ms,
            end_ms=c.end_ms,
            audio_url=self.storage.presign_get(c.audio_key) if c.audio_key else None,
            due=c.due,
            state=c.state,
            created_at=c.created_at,
        )

    async def create(self, user: User, body: CardCreate) -> Card:
        seg = (
            await self.s.execute(
                select(Segment)
                .where(Segment.id == body.segment_id, Segment.user_id == user.id)
                .options(selectinload(Segment.tokens))
            )
        ).scalar_one_or_none()
        if seg is None:
            raise NotFoundError("Sentence not found")
        if body.token_idx is not None:
            tok = next((t for t in seg.tokens if t.idx == body.token_idx), None)
        else:
            tok = next((t for t in seg.tokens if t.word == body.word), None)
        if tok is None or not tok.is_word:
            raise ValidationFailedError("That word is not in this sentence")
        existing = (
            await self.s.execute(
                select(Card.id).where(
                    Card.user_id == user.id, Card.word == tok.word, Card.segment_id == seg.id
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError(
                "A card for this word and sentence already exists", extra={"card_id": str(existing)}
            )
        defs = await definitions_for(DictionaryRepository(self.s), {tok.word: tok.pinyin})
        clip = await self.s.get(Clip, seg.clip_id)
        now = datetime.now(UTC)
        fsrs_state = srs.new_card(now)
        card = Card(
            id=uuid.uuid4(),
            user_id=user.id,
            word=tok.word,
            pinyin=tok.pinyin,
            definition=defs.get(tok.word, ""),
            sentence=seg.text,
            highlight_start=tok.char_start,
            highlight_end=tok.char_start + len(tok.word),
            translation=seg.translation,
            segment_id=seg.id,
            clip_id=seg.clip_id,
            start_ms=seg.start_ms,
            end_ms=seg.end_ms,
            fsrs=fsrs_state,
            due=now,
            state=int(fsrs_state["state"]),
        )
        if clip is not None and clip.audio_key:
            card.audio_key = await self._snippet(user, card, clip)
        self.s.add(card)
        # Adding a card means the learner is studying the word.
        await self.s.execute(
            insert(Vocab)
            .values(user_id=user.id, word=tok.word, state=VocabState.learning)
            .on_conflict_do_update(
                index_elements=[Vocab.user_id, Vocab.word],
                set_={"state": VocabState.learning, "updated_at": now},
                where=Vocab.state == VocabState.unknown,
            )
        )
        await self.s.commit()
        log.info("card_created", card_id=str(card.id), word=card.word)
        return card

    async def _snippet(self, user: User, card: Card, clip: Clip) -> str | None:
        assert clip.audio_key is not None
        start = max(card.start_ms - PAD_MS, 0) / 1000
        end_ms = card.end_ms + PAD_MS
        if clip.duration_ms:
            end_ms = min(end_ms, clip.duration_ms)
        Path(self.settings.tmp_dir).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.settings.tmp_dir) as tmp:
            src, out = Path(tmp) / "audio.m4a", Path(tmp) / "snippet.mp3"
            try:
                await self.storage.download_file(clip.audio_key, src)
                await cut_audio(src, out, start, end_ms / 1000)
            except MediaError as exc:
                log.warning("snippet_failed", card_id=str(card.id), error=str(exc))
                return None
            key = card_audio_key(user.id, card.id)
            await self.storage.upload_file(out, key, "audio/mpeg")
            return key

    async def list(
        self, user: User, limit: int, cursor: str | None, clip_id: uuid.UUID | None
    ) -> tuple[list[Card], str | None]:
        stmt = select(Card).where(Card.user_id == user.id)
        if clip_id is not None:
            stmt = stmt.where(Card.clip_id == clip_id)
        after = decode_cursor(cursor)
        if after:
            ts, cid = after
            stmt = stmt.where(or_(Card.created_at < ts, and_(Card.created_at == ts, Card.id < cid)))
        rows = list(
            (
                await self.s.execute(
                    stmt.order_by(Card.created_at.desc(), Card.id.desc()).limit(limit + 1)
                )
            ).scalars()
        )
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            nxt = encode_cursor(rows[-1].created_at, rows[-1].id)
        return rows, nxt

    async def get(self, user: User, card_id: uuid.UUID) -> Card:
        card = (
            await self.s.execute(select(Card).where(Card.id == card_id, Card.user_id == user.id))
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("Card not found")
        return card

    async def delete(self, user: User, card_id: uuid.UUID) -> None:
        card = await self.get(user, card_id)
        key = card.audio_key
        await self.s.execute(delete(Card).where(Card.id == card.id))
        await self.s.commit()
        if key:
            await self.storage.delete_prefix(key)

    async def due(self, user: User, limit: int) -> DueOut:
        now = datetime.now(UTC)
        base = select(Card).where(Card.user_id == user.id)
        cards = list(
            (
                await self.s.execute(base.where(Card.due <= now).order_by(Card.due).limit(limit))
            ).scalars()
        )
        due_count = (
            await self.s.execute(
                select(func.count())
                .select_from(Card)
                .where(Card.user_id == user.id, Card.due <= now)
            )
        ).scalar_one()
        total = (
            await self.s.execute(
                select(func.count()).select_from(Card).where(Card.user_id == user.id)
            )
        ).scalar_one()
        preview_sched = srs.scheduler(fuzz=False)
        return DueOut(
            due_count=int(due_count),
            total=int(total),
            cards=[
                DueCard(
                    **self.out(c).model_dump(), intervals=srs.preview(preview_sched, c.fsrs, now)
                )
                for c in cards
            ],
        )

    async def review(
        self, user: User, card_id: uuid.UUID, rating: str | int, duration_ms: int | None
    ) -> ReviewResult:
        card = (
            await self.s.execute(
                select(Card).where(Card.id == card_id, Card.user_id == user.id).with_for_update()
            )
        ).scalar_one_or_none()
        if card is None:
            raise NotFoundError("Card not found")
        r = srs.to_rating(rating)
        now = datetime.now(UTC)
        new_state, log_data = srs.review(self.sched, card.fsrs, r, now)
        card.fsrs = new_state
        card.due = datetime.fromisoformat(new_state["due"])
        card.state = int(new_state["state"])
        self.s.add(
            ReviewLog(
                card_id=card.id,
                user_id=user.id,
                rating=int(r),
                reviewed_at=now,
                duration_ms=duration_ms,
                log=log_data,
            )
        )
        await self.s.commit()
        return ReviewResult(card, int(r))
