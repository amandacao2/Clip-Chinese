import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Vocab, VocabState


class VocabRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def states(self, user_id: uuid.UUID, words: set[str]) -> dict[str, VocabState]:
        if not words:
            return {}
        rows = await self.s.execute(
            select(Vocab.word, Vocab.state).where(Vocab.user_id == user_id, Vocab.word.in_(words))
        )
        return {row[0]: row[1] for row in rows.all()}
