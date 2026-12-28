"""Recovery of clips that waited in the queue longer than arq keeps a job (one day)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.config import Settings
from app.core.state import AppState
from app.models import Clip, ClipStatus
from app.workers.context import WorkerContext
from app.workers.main import reconcile
from app.workers.queue import QUEUE_NAME, enqueue_clip
from arq.constants import job_key_prefix, result_key_prefix
from arq.worker import Worker, func
from sqlalchemy import update

from tests.test_pipeline import make_clip


async def test_expired_job_is_requeued(
    settings: Settings, app_state: AppState, media_dir: Path
) -> None:
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")
    async with app_state.sessionmaker() as s:
        await s.execute(
            update(Clip)
            .where(Clip.id == clip_id)
            .values(status=ClipStatus.queued, updated_at=datetime.now(UTC) - timedelta(days=3))
        )
        await s.commit()
    redis = app_state.redis
    await enqueue_clip(redis, clip_id, 1)
    # No worker ran for over a day: the job's payload is gone but it is still in the queue.
    await redis.delete(job_key_prefix + key)

    processed: list[str] = []

    async def process_clip(ctx: dict[str, object], clip: str, job_key: str) -> None:
        processed.append(job_key)

    async def drain() -> None:
        worker = Worker(
            [func(process_clip, name="process_clip")],
            redis_pool=redis,
            burst=True,
            handle_signals=False,
        )
        await worker.main()

    await drain()
    assert processed == []
    assert await redis.exists(result_key_prefix + key)  # arq recorded "job expired"

    wctx = WorkerContext(settings, app_state.engine, app_state.sessionmaker, app_state.storage)
    await reconcile({"wctx": wctx, "redis": redis})
    assert await redis.zscore(QUEUE_NAME, key) is not None
    await drain()
    assert processed == [key]
