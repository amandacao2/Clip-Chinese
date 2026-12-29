"""arq worker entrypoint: `arq app.workers.main.WorkerSettings`."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import structlog
from arq import Retry
from arq.connections import ArqRedis, RedisSettings
from arq.cron import cron
from arq.worker import func
from prometheus_client import start_http_server
from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.memory_redis import MEMORY_URL
from app.core.metrics import QUEUE_DEPTH
from app.db.session import make_engine, make_sessionmaker
from app.models import Clip, ClipStage, ClipStatus, Job, Segment
from app.providers.storage import make_storage
from app.services import pipeline
from app.workers.context import WorkerContext
from app.workers.queue import (
    clip_job_key,
    enqueue_translation,
    has_live_job,
    queue_depth,
    requeue_clip,
)

log = get_logger(__name__)
settings = get_settings()
TRANSLATION_RETRY_S = 120


def _wctx(ctx: dict[str, Any]) -> WorkerContext:
    wctx: WorkerContext = ctx["wctx"]
    return wctx


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(settings.log_level, settings.log_json)
    await open_context(ctx)
    if settings.env != "test":
        start_http_server(9100)


async def open_context(ctx: dict[str, Any]) -> None:
    engine = make_engine(settings)
    storage = make_storage(settings)
    await storage.ensure_bucket()
    wctx = WorkerContext(settings, engine, make_sessionmaker(engine), storage)
    from app.workers.providers import load_providers

    wctx.providers = await asyncio.to_thread(load_providers, settings)
    ctx["wctx"] = wctx
    log.info("worker_started", providers=sorted(wctx.providers))


async def shutdown(ctx: dict[str, Any]) -> None:
    wctx = ctx.get("wctx")
    if wctx is not None:
        await wctx.engine.dispose()
    log.info("worker_stopped")


_running: dict[str, asyncio.Task[str]] = {}


async def process_clip(ctx: dict[str, Any], clip_id: str, job_key: str) -> str:
    """Process a clip, once.

    arq marks a running job with a key that expires after the time limit. A laptop that
    sleeps pauses the job but not that clock, so arq starts the job a second time on waking.
    The second one waits for the first instead of doing the same work next to it.
    """
    if (first := _running.get(job_key)) is not None:
        log.info("job_already_running", job_id=job_key)
        return await asyncio.shield(first)
    task = _running[job_key] = asyncio.create_task(_process_clip(ctx, clip_id, job_key))
    try:
        return await task
    finally:
        del _running[job_key]


async def _process_clip(ctx: dict[str, Any], clip_id: str, job_key: str) -> str:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=job_key, clip_id=clip_id)
    tries: int = ctx.get("job_try", 1)
    try:
        result = await pipeline.process_clip(
            _wctx(ctx),
            uuid.UUID(clip_id),
            job_key,
            final_attempt=tries >= settings.job_max_tries,
        )
    except Exception as exc:
        # Exponential backoff: 10s, 40s, 90s ...
        raise Retry(defer=10 * tries * tries) from exc
    if result == "done":
        await enqueue_translation(ctx["redis"], uuid.UUID(clip_id))
    return result


async def translate_clip(ctx: dict[str, Any], clip_id: str) -> str:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=ctx.get("job_id"), clip_id=clip_id)
    return await pipeline.translate_clip(_wctx(ctx), uuid.UUID(clip_id))


async def reconcile(ctx: dict[str, Any]) -> None:
    """Re-enqueue clips stuck in `queued` (enqueue failed, or the job expired) and report depth."""
    wctx = _wctx(ctx)
    QUEUE_DEPTH.set(await queue_depth(ctx["redis"]))
    cutoff = datetime.now(UTC) - timedelta(minutes=10)
    async with wctx.sessionmaker() as s:
        rows = (
            await s.execute(
                select(Clip.id, Clip.attempts).where(
                    Clip.status == ClipStatus.queued, Clip.updated_at < cutoff
                )
            )
        ).all()
    for clip_id, attempts in rows:
        if await requeue_clip(ctx["redis"], clip_id, attempts):
            log.info("clip_requeued", clip_id=str(clip_id))
    await _recover_interrupted(wctx, ctx["redis"])
    await _resume_translations(wctx, ctx["redis"])


async def _resume_translations(wctx: WorkerContext, redis: ArqRedis) -> None:
    """Try again for clips with untranslated lines, e.g. because Ollama was not running."""
    unfinished = (
        select(Segment.clip_id)
        .join(Clip, Clip.id == Segment.clip_id)
        .where(
            Clip.status == ClipStatus.done,
            Segment.translation.is_(None) | Segment.embedding.is_(None),
        )
        .distinct()
        .limit(20)
    )
    async with wctx.sessionmaker() as s:
        clip_ids = list((await s.execute(unfinished)).scalars())
    for clip_id in clip_ids:
        await enqueue_translation(redis, clip_id, again=False)


async def restart_unfinished(ctx: dict[str, Any]) -> None:
    """Queue every unfinished clip from the start. For `app.local`, whose queue is in memory:
    when it starts, nothing is running and nothing is queued."""
    wctx = _wctx(ctx)
    unfinished = Clip.status.in_([ClipStatus.queued, ClipStatus.processing])
    async with wctx.sessionmaker() as s:
        found = await s.execute(select(Clip).where(unfinished).order_by(Clip.created_at))
        waiting = []
        for clip in found.scalars():
            clip.status, clip.stage, clip.progress = ClipStatus.queued, ClipStage.queued, 0.0
            waiting.append((clip.id, clip.attempts))
        await s.commit()
    for clip_id, attempts in waiting:
        await requeue_clip(ctx["redis"], clip_id, attempts)
    log.info("unfinished_clips_queued", count=len(waiting))


async def _recover_interrupted(wctx: WorkerContext, redis: ArqRedis) -> None:
    """Restart clips marked `processing` that no job is working on any more.

    That happens when a job hits the time limit or its worker is killed. After
    `job_max_tries` attempts the clip is failed, so the user can see it and retry.
    """
    cutoff = datetime.now(UTC) - timedelta(minutes=1)
    stale = (Clip.status == ClipStatus.processing, Clip.updated_at < cutoff)
    async with wctx.sessionmaker() as s:
        rows = (await s.execute(select(Clip.id, Clip.attempts).where(*stale))).all()
    for clip_id, attempts in rows:
        if await has_live_job(redis, clip_id, attempts):
            continue
        async with wctx.sessionmaker() as s:
            # Checked again under a lock: the job may have finished in the meantime.
            clip = (
                await s.execute(select(Clip).where(Clip.id == clip_id, *stale).with_for_update())
            ).scalar_one_or_none()
            if clip is None or clip.attempts != attempts:
                continue
            if attempts >= wctx.settings.job_max_tries:
                clip.status, clip.stage = ClipStatus.failed, ClipStage.failed
                clip.error = "Processing was interrupted or took too long"
                await s.commit()
                log.warning("clip_abandoned", clip_id=str(clip_id), attempts=attempts)
                continue
            clip.attempts = attempts + 1
            clip.status, clip.stage, clip.progress = ClipStatus.queued, ClipStage.queued, 0.0
            key = clip_job_key(clip_id, clip.attempts)
            s.add(Job(clip_id=clip_id, kind="process", idempotency_key=key))
            await s.commit()
        await requeue_clip(redis, clip_id, attempts + 1)
        log.info("clip_restarted", clip_id=str(clip_id), attempt=attempts + 1)


async def reanalyze_segment(ctx: dict[str, Any], segment_id: str) -> str:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=ctx.get("job_id"), segment_id=segment_id)
    return await pipeline.reanalyze_segment(_wctx(ctx), uuid.UUID(segment_id))


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        process_clip,
        reanalyze_segment,
        # A clip whose translation was postponed is tried again after this long.
        func(translate_clip, keep_result=TRANSLATION_RETRY_S),
    ]
    cron_jobs: ClassVar[list[Any]] = [cron(reconcile, second={0, 30})]
    on_startup = startup
    on_shutdown = shutdown
    # app.local keeps the queue in its own memory and runs these jobs itself.
    redis_settings = (
        None if settings.redis_url == MEMORY_URL else RedisSettings.from_dsn(settings.redis_url)
    )
    max_jobs = settings.worker_concurrency
    job_timeout = settings.job_timeout_s
    max_tries = settings.job_max_tries
    keep_result = 3600
    # Let in-flight jobs finish on SIGTERM before the pod is killed.
    job_completion_wait = 60
    health_check_interval = 30
