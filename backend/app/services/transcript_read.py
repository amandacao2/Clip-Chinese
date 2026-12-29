"""Transcript and clip-analysis read models, scoped to the requesting user."""

import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFoundError
from app.models import Clip, Segment, User, VocabState
from app.repositories.vocab import VocabRepository
from app.schemas.transcript import (
    ClipAnalysis,
    SegmentOut,
    TokenOut,
    TranscriptOut,
    WordStat,
)
from app.services.nlp import Segmenter
from app.services.textnorm import CJK_RE


class TranscriptReader:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session
        self.vocab = VocabRepository(session)

    async def _clip(self, user: User, clip_id: uuid.UUID) -> Clip:
        clip = (
            await self.s.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
        ).scalar_one_or_none()
        if clip is None:
            raise NotFoundError("Clip not found")
        return clip

    async def _segments(self, clip_id: uuid.UUID) -> list[Segment]:
        stmt = (
            select(Segment)
            .where(Segment.clip_id == clip_id)
            .options(selectinload(Segment.tokens))
            .order_by(Segment.idx)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def transcript(self, user: User, clip_id: uuid.UUID) -> TranscriptOut:
        await self._clip(user, clip_id)
        segments = await self._segments(clip_id)
        words = {t.word for s in segments for t in s.tokens if t.is_word}
        states = await self.vocab.states(user.id, words)
        out = [
            SegmentOut(
                id=s.id,
                idx=s.idx,
                start_ms=s.start_ms,
                end_ms=s.end_ms,
                text=s.text,
                source=s.source,
                confidence=s.confidence,
                asr_text=s.asr_text,
                ocr_text=s.ocr_text,
                translation=s.translation,
                analyzed=s.analyzed_at is not None,
                tokens=[
                    TokenOut(
                        idx=t.idx,
                        word=t.word,
                        pinyin=t.pinyin,
                        is_word=t.is_word,
                        char_start=t.char_start,
                        definition=t.definition,
                        vocab_state=states.get(t.word, VocabState.unknown),
                    )
                    for t in s.tokens
                ],
            )
            for s in segments
        ]
        return TranscriptOut(clip_id=clip_id, segments=out)

    async def analysis(
        self, user: User, clip_id: uuid.UUID, segmenter: Segmenter, top_n: int = 20
    ) -> ClipAnalysis:
        await self._clip(user, clip_id)
        segments = await self._segments(clip_id)
        # Numbers and Latin words aren't vocabulary to learn.
        tokens = [t for s in segments for t in s.tokens if t.is_word and CJK_RE.search(t.word)]
        counts = Counter(t.word for t in tokens)
        by_word = {t.word: t for t in tokens}
        states = await self.vocab.states(user.id, set(counts))
        considered = [t for t in tokens if states.get(t.word) != VocabState.ignored]
        known = sum(1 for t in considered if states.get(t.word) == VocabState.known)
        candidates = [
            w
            for w in counts
            if states.get(w, VocabState.unknown) in {VocabState.unknown, VocabState.learning}
        ]
        scored = sorted(
            ((w, counts[w] * segmenter.frequency_weight(w)) for w in candidates),
            key=lambda x: (-x[1], x[0]),
        )[:top_n]
        return ClipAnalysis(
            clip_id=clip_id,
            total_words=len(tokens),
            unique_words=len(counts),
            known_pct=round(100 * known / len(considered), 1) if considered else 0.0,
            top_unknown=[
                WordStat(
                    word=w,
                    pinyin=by_word[w].pinyin,
                    definition=by_word[w].definition,
                    count=counts[w],
                    score=round(score, 3),
                )
                for w, score in scored
            ],
        )
