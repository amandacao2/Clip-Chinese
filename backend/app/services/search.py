"""Sentence search over the user's own clips."""

import uuid

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.pagination import decode_cursor, encode_cursor
from app.models import Clip, Segment, Token, User
from app.providers.embeddings import EmbeddingProvider
from app.schemas.explain import SearchHit, SearchPage
from app.services.nlp import Segmenter
from app.services.retrieval import Retriever, tsquery_terms
from app.services.textnorm import to_simplified


def _hit(seg: Segment, title: str, score: float | None = None) -> SearchHit:
    return SearchHit(
        segment_id=seg.id,
        clip_id=seg.clip_id,
        clip_title=title,
        text=seg.text,
        translation=seg.translation,
        start_ms=seg.start_ms,
        score=score,
    )


class SearchService:
    def __init__(
        self, session: AsyncSession, embedder: EmbeddingProvider | None, segmenter: Segmenter
    ) -> None:
        self.s = session
        self.embedder = embedder
        self.segmenter = segmenter

    async def by_word(self, user: User, word: str, limit: int, cursor: str | None) -> SearchPage:
        word = to_simplified(word.strip())
        has_word = (
            select(Token.id).where(Token.segment_id == Segment.id, Token.word == word).exists()
        )
        stmt = (
            select(Segment, Clip.title)
            .join(Clip, Segment.clip_id == Clip.id)
            .where(Segment.user_id == user.id, has_word)
        )
        after = decode_cursor(cursor)
        if after:
            ts, sid = after
            stmt = stmt.where(
                or_(Segment.created_at < ts, and_(Segment.created_at == ts, Segment.id < sid))
            )
        rows = (
            await self.s.execute(
                stmt.order_by(Segment.created_at.desc(), Segment.id.desc()).limit(limit + 1)
            )
        ).all()
        nxt = None
        if len(rows) > limit:
            rows = rows[:limit]
            last = rows[-1][0]
            nxt = encode_cursor(last.created_at, last.id)
        return SearchPage(mode="word", items=[_hit(s, t) for s, t in rows], next_cursor=nxt)

    async def similar_to(self, user: User, segment_id: uuid.UUID, limit: int) -> SearchPage:
        seg = (
            await self.s.execute(
                select(Segment).where(Segment.id == segment_id, Segment.user_id == user.id)
            )
        ).scalar_one_or_none()
        if seg is None:
            raise NotFoundError("Sentence not found")
        qvec = list(seg.embedding) if seg.embedding is not None else None
        if qvec is None and self.embedder is None:
            return await self._fts(user, seg.text, limit, exclude=seg.id)
        r = Retriever(self.s, self.embedder or _Unavailable(), self.segmenter)
        hits = await r.similar_sentences(user.id, seg.text, limit, exclude=seg.id, query_vec=qvec)
        return SearchPage(mode="similar", items=[_sentence_hit(h) for h in hits])

    async def query(self, user: User, q: str, limit: int) -> SearchPage:
        if self.embedder is None:
            return await self._fts(user, q, limit)
        r = Retriever(self.s, self.embedder, self.segmenter)
        hits = await r.similar_sentences(user.id, q, limit, min_sim=0.2)
        return SearchPage(mode="query", items=[_sentence_hit(h) for h in hits])

    async def _fts(
        self, user: User, q: str, limit: int, exclude: uuid.UUID | None = None
    ) -> SearchPage:
        terms = tsquery_terms(self.segmenter, q)
        if not terms:
            return SearchPage(mode="query", items=[])
        tsq = func.to_tsquery("simple", terms)
        stmt = (
            select(Segment, Clip.title, func.ts_rank_cd(Segment.tsv, tsq).label("rank"))
            .join(Clip, Segment.clip_id == Clip.id)
            .where(Segment.user_id == user.id, Segment.tsv.op("@@")(tsq))
        )
        if exclude is not None:
            stmt = stmt.where(Segment.id != exclude)
        rows = (
            await self.s.execute(
                stmt.order_by(func.ts_rank_cd(Segment.tsv, tsq).desc()).limit(limit)
            )
        ).all()
        return SearchPage(mode="query", items=[_hit(s, t, float(r)) for s, t, r in rows])


def _sentence_hit(h: object) -> SearchHit:
    from app.services.retrieval import SentenceHit

    assert isinstance(h, SentenceHit)
    return SearchHit(
        segment_id=h.segment_id,
        clip_id=h.clip_id,
        clip_title=h.clip_title,
        text=h.text,
        translation=h.translation,
        start_ms=h.start_ms,
        score=h.score,
    )


class _Unavailable:
    name = "none"
    dim = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotFoundError("No embedding available for this sentence yet")
