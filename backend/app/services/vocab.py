"""Per-user word states, for words that occur in the user's clips."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models import Segment, Token, User, Vocab, VocabState
from app.schemas.cards import VocabOut


class VocabService:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def set(self, user: User, word: str, state: VocabState) -> VocabOut:
        in_clip = (
            select(Token.id)
            .join(Segment, Token.segment_id == Segment.id)
            .where(Segment.user_id == user.id, Token.word == word, Token.is_word)
            .limit(1)
        )
        if (await self.s.execute(in_clip)).first() is None:
            raise NotFoundError("That word is not in any of your clips")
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
        return VocabOut(word=word, state=state, updated_at=now)
