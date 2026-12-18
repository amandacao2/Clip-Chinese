import uuid
from datetime import datetime

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Clip, Job, Segment


class ClipRepository:
    """All queries are scoped by user_id for data isolation."""

    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, user_id: uuid.UUID, clip_id: uuid.UUID) -> Clip | None:
        stmt = select(Clip).where(Clip.id == clip_id, Clip.user_id == user_id)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def get_for_update(self, clip_id: uuid.UUID) -> Clip | None:
        """Worker-side lock; skips rows another worker is already processing."""
        stmt = select(Clip).where(Clip.id == clip_id).with_for_update(skip_locked=True)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def list_page(
        self,
        user_id: uuid.UUID,
        limit: int,
        after: tuple[datetime, uuid.UUID] | None,
    ) -> list[Clip]:
        stmt = select(Clip).where(Clip.user_id == user_id)
        if after:
            ts, cid = after
            stmt = stmt.where(or_(Clip.created_at < ts, and_(Clip.created_at == ts, Clip.id < cid)))
        stmt = stmt.order_by(Clip.created_at.desc(), Clip.id.desc()).limit(limit + 1)
        return list((await self.s.execute(stmt)).scalars())

    async def add(self, clip: Clip) -> Clip:
        self.s.add(clip)
        await self.s.flush()
        return clip

    async def delete(self, clip: Clip) -> None:
        await self.s.delete(clip)

    async def add_job(self, job: Job) -> Job:
        self.s.add(job)
        await self.s.flush()
        return job

    async def job_by_key(self, key: str) -> Job | None:
        return (
            await self.s.execute(select(Job).where(Job.idempotency_key == key))
        ).scalar_one_or_none()

    async def clear_segments(self, clip_id: uuid.UUID) -> None:
        await self.s.execute(delete(Segment).where(Segment.clip_id == clip_id))
