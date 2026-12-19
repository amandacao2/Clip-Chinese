"""Transcript and clip-analysis read models, scoped to the requesting user."""

import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import NotFoundError
from app.models import Clip, ScriptPref, Segment, User, VocabState
from app.repositories.dictionary import DictionaryRepository
from app.repositories.vocab import VocabRepository
from app.schemas.transcript import (
    ClipAnalysis,
    SegmentOut,
    TokenOut,
    TranscriptOut,
    WordStat,
)
from app.services.dictionary import definitions_for
from app.services.nlp import Segmenter
from app.services.textnorm import to_traditional

HSK_KEYS = [str(i) for i in range(1, 8)] + ["none"]


def usefulness(hsk_level: int | None, freq_weight: float) -> float:
    """How worth learning a word is: lower HSK bands and common words score higher.
    Bands 1..7 map to 1.0..0.4; non-HSK words get 0.3. Blended 60/40 with corpus frequency."""
    hsk = 0.3 if hsk_level is None else 1.0 - (hsk_level - 1) * 0.1
    return round(0.6 * hsk + 0.4 * freq_weight, 4)


class TranscriptReader:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session
        self.dict = DictionaryRepository(session)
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

    async def transcript(
        self, user: User, clip_id: uuid.UUID, script: ScriptPref | None = None
    ) -> TranscriptOut:
        await self._clip(user, clip_id)
        script = script or user.script_pref
        segments = await self._segments(clip_id)
        word_pins = {t.word: t.pinyin for s in segments for t in s.tokens if t.is_word}
        defs = await definitions_for(self.dict, word_pins)
        states = await self.vocab.states(user.id, set(word_pins))
        conv = to_traditional if script == ScriptPref.traditional else (lambda x: x)
        out = [
            SegmentOut(
                id=s.id,
                idx=s.idx,
                start_ms=s.start_ms,
                end_ms=s.end_ms,
                text=s.text,
                display_text=conv(s.text),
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
                        display=conv(t.word),
                        pinyin=t.pinyin,
                        hsk_level=t.hsk_level,
                        is_word=t.is_word,
                        char_start=t.char_start,
                        definition=defs.get(t.word, "") if t.is_word else "",
                        vocab_state=states.get(t.word, VocabState.unknown),
                    )
                    for t in s.tokens
                ],
            )
            for s in segments
        ]
        return TranscriptOut(clip_id=clip_id, script=script.value, segments=out)

    async def analysis(
        self, user: User, clip_id: uuid.UUID, segmenter: Segmenter, top_n: int = 20
    ) -> ClipAnalysis:
        await self._clip(user, clip_id)
        segments = await self._segments(clip_id)
        tokens = [t for s in segments for t in s.tokens if t.is_word]
        counts = Counter(t.word for t in tokens)
        pins = {t.word: t.pinyin for t in tokens}
        levels = {t.word: t.hsk_level for t in tokens}
        states = await self.vocab.states(user.id, set(counts))
        considered = [t for t in tokens if states.get(t.word) != VocabState.ignored]
        known = sum(1 for t in considered if states.get(t.word) == VocabState.known)
        dist = dict.fromkeys(HSK_KEYS, 0)
        for w in counts:
            lv = levels[w]
            dist[str(lv) if lv else "none"] += 1
        candidates = [
            w
            for w in counts
            if states.get(w, VocabState.unknown) in {VocabState.unknown, VocabState.learning}
        ]
        scored = sorted(
            (
                (w, counts[w] * usefulness(levels[w], segmenter.frequency_weight(w)))
                for w in candidates
            ),
            key=lambda x: (-x[1], x[0]),
        )[:top_n]
        defs = await definitions_for(self.dict, {w: pins[w] for w, _ in scored})
        return ClipAnalysis(
            clip_id=clip_id,
            total_words=len(tokens),
            unique_words=len(counts),
            known_pct=round(100 * known / len(considered), 1) if considered else 0.0,
            hsk_distribution=dist,
            top_unknown=[
                WordStat(
                    word=w,
                    pinyin=pins[w],
                    definition=defs.get(w, ""),
                    hsk_level=levels[w],
                    count=counts[w],
                    score=round(score, 3),
                )
                for w, score in scored
            ],
        )
