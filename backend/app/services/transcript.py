"""Transcript persistence and read models."""

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Segment, SegmentSource


@dataclass
class SegmentDraft:
    start_ms: int
    end_ms: int
    text: str
    source: SegmentSource
    confidence: float
    asr_text: str | None = None
    asr_confidence: float | None = None
    ocr_text: str | None = None
    ocr_confidence: float | None = None


def text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()


async def replace_segments(
    session: AsyncSession, clip_id: uuid.UUID, user_id: uuid.UUID, drafts: list[SegmentDraft]
) -> list[Segment]:
    """Idempotently replace a clip's segments (a retried job overwrites prior output)."""
    await session.execute(delete(Segment).where(Segment.clip_id == clip_id))
    rows = [
        Segment(
            clip_id=clip_id,
            user_id=user_id,
            idx=i,
            start_ms=d.start_ms,
            end_ms=d.end_ms,
            text=d.text,
            source=d.source,
            confidence=round(d.confidence, 4),
            asr_text=d.asr_text,
            asr_confidence=d.asr_confidence,
            ocr_text=d.ocr_text,
            ocr_confidence=d.ocr_confidence,
            text_hash=text_hash(d.text),
        )
        for i, d in enumerate(drafts)
    ]
    session.add_all(rows)
    await session.flush()
    return rows
