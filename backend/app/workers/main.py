"""arq worker entrypoint: `arq app.workers.main.WorkerSettings`."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import structlog
from arq import Retry
from arq.connections import RedisSettings
from arq.cron import cron
from prometheus_client import start_http_server
from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.metrics import QUEUE_DEPTH
from app.db.session import make_engine, make_sessionmaker
from app.models import Clip, ClipStatus
from app.providers.storage import ObjectStorage
from app.services import pipeline
from app.workers.context import WorkerContext
from app.workers.queue import queue_depth, requeue_clip

log = get_logger(__name__)
settings = get_settings()


def _wctx(ctx: dict[str, Any]) -> WorkerContext:
    wctx: WorkerContext = ctx["wctx"]
    return wctx


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(settings.log_level, settings.log_json)
    engine = make_engine(settings)
    storage = ObjectStorage(settings)
    await storage.ensure_bucket()
    wctx = WorkerContext(settings, engine, make_sessionmaker(engine), storage)
    from app.workers.providers import load_providers

    wctx.providers = load_providers(settings)
    ctx["wctx"] = wctx
    if settings.env != "test":
        start_http_server(9100)
    log.info("worker_started", providers=sorted(wctx.providers))


async def shutdown(ctx: dict[str, Any]) -> None:
    wctx = ctx.get("wctx")
    if wctx is not None:
        await wctx.engine.dispose()
    log.info("worker_stopped")


async def process_clip(ctx: dict[str, Any], clip_id: str, job_key: str) -> str:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=job_key, clip_id=clip_id)
    tries: int = ctx.get("job_try", 1)
    try:
        return await pipeline.process_clip(
            _wctx(ctx),
            uuid.UUID(clip_id),
            job_key,
            final_attempt=tries >= settings.job_max_tries,
        )
    except Exception as exc:
        # Exponential backoff: 10s, 40s, 90s ...
        raise Retry(defer=10 * tries * tries) from exc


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


async def reanalyze_segment(ctx: dict[str, Any], segment_id: str) -> str:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=ctx.get("job_id"), segment_id=segment_id)
    return await pipeline.reanalyze_segment(_wctx(ctx), uuid.UUID(segment_id))


class WorkerSettings:
    functions: ClassVar[list[Any]] = [process_clip, reanalyze_segment]
    cron_jobs: ClassVar[list[Any]] = [cron(reconcile, second={0, 30})]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = settings.worker_concurrency
    job_timeout = settings.job_timeout_s
    max_tries = settings.job_max_tries
    keep_result = 3600
    # Let in-flight jobs finish on SIGTERM before the pod is killed.
    job_completion_wait = 60
    health_check_interval = 30
