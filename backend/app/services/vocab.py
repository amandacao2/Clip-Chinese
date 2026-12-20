"""Per-user vocabulary states."""

import base64
import json
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailedError
from app.models import HskWord, User, Vocab, VocabState
from app.schemas.cards import VocabOut
from app.services.textnorm import to_simplified


class VocabService:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def list_words(
        self, user: User, state: VocabState | None, limit: int, cursor: str | None
    ) -> tuple[list[VocabOut], str | None]:
        stmt = (
            select(Vocab, HskWord.level)
            .outerjoin(HskWord, HskWord.word == Vocab.word)
            .where(Vocab.user_id == user.id)
        )
        if state is not None:
            stmt = stmt.where(Vocab.state == state)
        after = decode_word_cursor(cursor)
        if after:
            ts, last_word = after
            stmt = stmt.where(
                or_(
                    Vocab.updated_at < ts,
                    and_(Vocab.updated_at == ts, Vocab.word < last_word),
                )
            )
        rows = (
            await self.s.execute(
                stmt.order_by(Vocab.updated_at.desc(), Vocab.word.desc()).limit(limit + 1)
            )
        ).all()
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            last = rows[-1][0]
            nxt = encode_word_cursor(last.updated_at, last.word)
        return [
            VocabOut(word=v.word, state=v.state, hsk_level=lv, updated_at=v.updated_at)
            for v, lv in rows
        ], nxt

    async def set(self, user: User, word: str, state: VocabState) -> VocabOut:
        word = to_simplified(word.strip())
        if not word or len(word) > 64:
            raise ValidationFailedError("Invalid word")
        now = datetime.now(UTC)
        await self.s.execute(
            insert(Vocab)
            .values(user_id=user.id, word=word, state=state, created_at=now, updated_at=now)
            .on_conflict_do_update(
                index_elements=[Vocab.user_id, Vocab.word],
                set_={"state": state, "updated_at": now},
            )
        )
        await self.s.commit()
        level = (await self.s.execute(select(HskWord.level).where(HskWord.word == word))).scalar()
        return VocabOut(word=word, state=state, hsk_level=level, updated_at=now)

    async def bulk(
        self, user: User, state: VocabState, hsk_max_level: int | None, words: list[str] | None
    ) -> int:
        if hsk_max_level is not None:
            targets = list(
                (
                    await self.s.execute(select(HskWord.word).where(HskWord.level <= hsk_max_level))
                ).scalars()
            )
        else:
            targets = sorted({to_simplified(w.strip()) for w in words or [] if w.strip()})
        if not targets:
            return 0
        now = datetime.now(UTC)
        for i in range(0, len(targets), 1000):
            chunk = targets[i : i + 1000]
            await self.s.execute(
                insert(Vocab)
                .values(
                    [
                        {
                            "user_id": user.id,
                            "word": w,
                            "state": state,
                            "created_at": now,
                            "updated_at": now,
                        }
                        for w in chunk
                    ]
                )
                .on_conflict_do_update(
                    index_elements=[Vocab.user_id, Vocab.word],
                    set_={"state": state, "updated_at": now},
                )
            )
        await self.s.commit()
        return len(targets)


def encode_word_cursor(ts: datetime, word: str) -> str:
    raw = json.dumps([ts.isoformat(), word], ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_word_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        ts, word = json.loads(base64.urlsafe_b64decode(cursor + pad))
        return datetime.fromisoformat(ts), str(word)
    except (ValueError, TypeError) as exc:
        raise ValidationFailedError("Invalid cursor") from exc
