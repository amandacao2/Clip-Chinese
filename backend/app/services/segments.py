"""Segment edits: update text and queue re-analysis of that segment only."""

import uuid
from dataclasses import dataclass

from arq.connections import ArqRedis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models import Segment, SegmentSource, Token, User
from app.services.textnorm import normalize
from app.services.transcript import text_hash
from app.workers.queue import enqueue_segment


@dataclass
class EditResult:
    segment: Segment
    job_key: str


class SegmentService:
    def __init__(self, session: AsyncSession, redis: ArqRedis) -> None:
        self.s = session
        self.redis = redis

    async def edit(self, user: User, segment_id: uuid.UUID, text: str) -> EditResult:
        seg = (
            await self.s.execute(
                select(Segment).where(Segment.id == segment_id, Segment.user_id == user.id)
            )
        ).scalar_one_or_none()
        if seg is None:
            raise NotFoundError("Segment not found")
        clean = normalize(text)
        seg.text = clean
        seg.text_hash = text_hash(clean)
        seg.source = SegmentSource.user
        seg.confidence = 1.0
        seg.translation = None
        seg.analyzed_at = None
        seg.tokens_text = ""
        seg.embedding = None
        await self.s.execute(delete(Token).where(Token.segment_id == seg.id))
        await self.s.commit()
        key = await enqueue_segment(self.redis, seg.id, seg.text_hash)
        return EditResult(seg, key)
