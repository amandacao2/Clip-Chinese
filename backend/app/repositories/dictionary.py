from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DictionaryEntry, HskWord


class DictionaryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def lookup_many(self, words: set[str]) -> dict[str, list[DictionaryEntry]]:
        if not words:
            return {}
        stmt = select(DictionaryEntry).where(DictionaryEntry.simplified.in_(words))
        out: dict[str, list[DictionaryEntry]] = {}
        for e in (await self.s.execute(stmt)).scalars():
            out.setdefault(e.simplified, []).append(e)
        return out

    async def lookup(self, word: str) -> list[DictionaryEntry]:
        stmt = (
            select(DictionaryEntry)
            .where(or_(DictionaryEntry.simplified == word, DictionaryEntry.traditional == word))
            .order_by(DictionaryEntry.id)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def hsk(self, word: str) -> int | None:
        row = await self.s.get(HskWord, word)
        return int(row.level) if row else None
