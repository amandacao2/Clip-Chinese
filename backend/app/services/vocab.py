"""Per-user word states, for words that occur in the user's clips."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models import Segment, Token, User, Vocab, VocabState
from app.schemas.cards import NewWord, VocabOut, VocabPatch
from app.services.textnorm import CJK_RE


class VocabService:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def new_words(self, user: User) -> list[NewWord]:
        """Every Chinese word in the user's clips that isn't known or ignored, most frequent
        first. A word read in several ways gets its most common reading."""
        n = func.count()
        stmt = (
            select(Token.word, Token.pinyin, Token.definition, Vocab.state, Vocab.starred, n)
            .join(Segment, Token.segment_id == Segment.id)
            .outerjoin(Vocab, and_(Vocab.user_id == user.id, Vocab.word == Token.word))
            .where(
                Segment.user_id == user.id,
                Token.is_word,
                or_(
                    Vocab.state.is_(None),
                    Vocab.state.in_([VocabState.unknown, VocabState.learning]),
                ),
            )
            .group_by(Token.word, Token.pinyin, Token.definition, Vocab.state, Vocab.starred)
            .order_by(n.desc(), Token.word, Token.pinyin)
        )
        out: dict[str, NewWord] = {}
        for word, pinyin, definition, state, starred, _ in (await self.s.execute(stmt)).all():
            if word not in out and CJK_RE.search(word):
                out[word] = NewWord(
                    word=word,
                    pinyin=pinyin,
                    definition=definition,
                    state=state or VocabState.unknown,
                    starred=bool(starred),
                )
        return list(out.values())

    async def set(self, user: User, word: str, patch: VocabPatch) -> VocabOut:
        in_clip = (
            select(Token.id)
            .join(Segment, Token.segment_id == Segment.id)
            .where(Segment.user_id == user.id, Token.word == word, Token.is_word)
            .limit(1)
        )
        if (await self.s.execute(in_clip)).first() is None:
            raise NotFoundError("That word is not in any of your clips")
        now = datetime.now(UTC)
        changes: dict[str, Any] = patch.model_dump(exclude_none=True)
        if patch.state == VocabState.known:
            changes["starred"] = False  # stars mark words still to learn
        values = {"state": VocabState.unknown, "starred": False} | changes
        row = (
            await self.s.execute(
                insert(Vocab)
                .values(user_id=user.id, word=word, created_at=now, updated_at=now, **values)
                .on_conflict_do_update(
                    index_elements=[Vocab.user_id, Vocab.word],
                    set_=changes | {"updated_at": now},
                )
                .returning(Vocab.state, Vocab.starred)
            )
        ).one()
        await self.s.commit()
        return VocabOut(word=word, state=row.state, starred=row.starred, updated_at=now)
