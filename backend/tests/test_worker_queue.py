"""Recovery of clips whose queue job was lost, and limits on how heavy a job can get."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.models import Clip, ClipStatus, Job
from app.services.media import extract_frames
from app.workers import main as worker_main
from app.workers.context import WorkerContext
from app.workers.main import reconcile
from app.workers.queue import QUEUE_NAME, enqueue_clip
from arq.constants import job_key_prefix, result_key_prefix
from arq.worker import Worker, func
from sqlalchemy import select, update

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


async def _mark_processing(app_state: AppState, clip_id: uuid.UUID, attempts: int) -> None:
    async with app_state.sessionmaker() as s:
        await s.execute(
            update(Clip)
            .where(Clip.id == clip_id)
            .values(
                status=ClipStatus.processing,
                attempts=attempts,
                updated_at=datetime.now(UTC) - timedelta(minutes=5),
            )
        )
        await s.commit()


async def test_interrupted_clip_restarts_then_fails(
    settings: Settings, app_state: AppState, media_dir: Path
) -> None:
    clip_id, _key = await make_clip(app_state, media_dir / "clip.mp4")
    redis = app_state.redis
    wctx = WorkerContext(settings, app_state.engine, app_state.sessionmaker, app_state.storage)
    ctx = {"wctx": wctx, "redis": redis}

    # A clip whose job is still alive is left alone.
    await _mark_processing(app_state, clip_id, attempts=1)
    await enqueue_clip(redis, clip_id, 1)
    await reconcile(ctx)
    async with app_state.sessionmaker() as s:
        clip = await s.get_one(Clip, clip_id)
        assert (clip.status, clip.attempts) == (ClipStatus.processing, 1)

    # The job hit its time limit, or the worker was killed: it starts over as attempt 2.
    await redis.flushdb()
    await reconcile(ctx)
    retry_key = f"clip:{clip_id}:2"
    assert await redis.zscore(QUEUE_NAME, retry_key) is not None
    async with app_state.sessionmaker() as s:
        clip = await s.get_one(Clip, clip_id)
        assert (clip.status, clip.attempts) == (ClipStatus.queued, 2)
        jobs = await s.execute(select(Job).where(Job.idempotency_key == retry_key))
        assert jobs.scalar_one().clip_id == clip_id

    # After the last attempt it fails, which lets the user see it and retry.
    await redis.flushdb()
    await _mark_processing(app_state, clip_id, attempts=settings.job_max_tries)
    await reconcile(ctx)
    async with app_state.sessionmaker() as s:
        clip = await s.get_one(Clip, clip_id)
        assert clip.status == ClipStatus.failed
        assert clip.error
    assert await redis.zcard(QUEUE_NAME) == 0


async def test_large_frames_are_scaled_down(tmp_path: Path, media_dir: Path) -> None:
    small = await extract_frames(media_dir / "clip.mp4", tmp_path / "a", 1, 0.4, max_width=100)
    full = await extract_frames(media_dir / "clip.mp4", tmp_path / "b", 1, 0.4, max_width=5000)

    async def width(p: Path) -> int:
        args = ("-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", str(p))
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", *args, stdout=asyncio.subprocess.PIPE
        )
        return int((await proc.communicate())[0])

    assert await width(small[0]) == 100
    assert await width(full[0]) > 100


async def test_job_started_twice_runs_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """After a laptop sleeps, arq starts a job again although it is still running."""
    runs = 0
    finish = asyncio.Event()

    async def slow(*args: object, **kwargs: object) -> str:
        nonlocal runs
        runs += 1
        await finish.wait()
        return "failed"

    monkeypatch.setattr(worker_main.pipeline, "process_clip", slow)
    ctx = {"wctx": None}
    clip_id = str(uuid.uuid4())
    both = [asyncio.create_task(worker_main.process_clip(ctx, clip_id, "k")) for _ in range(2)]
    await asyncio.sleep(0.05)
    finish.set()
    assert await asyncio.gather(*both) == ["failed", "failed"]
    assert runs == 1
    assert await worker_main.process_clip(ctx, clip_id, "k") == "failed"
    assert runs == 2


async def test_unfinished_clips_are_queued_on_start(
    settings: Settings, app_state: AppState, media_dir: Path
) -> None:
    """The local app keeps its queue in memory, so after a restart it is empty."""
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")
    await _mark_processing(app_state, clip_id, attempts=1)
    wctx = WorkerContext(settings, app_state.engine, app_state.sessionmaker, app_state.storage)
    await worker_main.restart_unfinished({"wctx": wctx, "redis": app_state.redis})
    assert await app_state.redis.zscore(QUEUE_NAME, key) is not None
    async with app_state.sessionmaker() as s:
        clip = await s.get_one(Clip, clip_id)
    assert clip.status == ClipStatus.queued
