"""Clip processing pipeline run by background workers.

Idempotent: a job whose clip is already done (or being processed by another worker)
is a no-op, and every stage overwrites its own outputs, so a retry after a crash
starts cleanly.
"""

import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.logging import get_logger
from app.core.metrics import JOB_DURATION, JOB_FAILURES, JOBS_COMPLETED
from app.models import Clip, ClipStage, ClipStatus, Job
from app.services.media import MediaError, extract_audio
from app.workers.context import WorkerContext

log = get_logger(__name__)


class PermanentJobError(Exception):
    """A failure that retrying will not fix (bad media, unsupported content)."""


@dataclass
class JobRun:
    clip_id: uuid.UUID
    user_id: uuid.UUID
    workdir: Path
    source: Path
    has_video: bool
    duration_ms: int
    wav: Path | None = None
    artifacts: dict[str, object] = field(default_factory=dict)


Stage = Callable[[WorkerContext, JobRun], Awaitable[None]]


async def stage_extract_audio(ctx: WorkerContext, run: JobRun) -> None:
    wav = run.workdir / "audio.wav"
    m4a = run.workdir / "audio.m4a"
    try:
        await extract_audio(run.source, wav, m4a)
    except MediaError as exc:
        raise PermanentJobError(f"Audio extraction failed: {exc}") from exc
    key = f"users/{run.user_id}/clips/{run.clip_id}/audio.m4a"
    await ctx.storage.upload_file(m4a, key, "audio/mp4")
    async with ctx.sessionmaker() as s:
        clip = await s.get(Clip, run.clip_id)
        if clip is not None:
            clip.audio_key = key
            await s.commit()
    run.wav = wav


# (stage, progress at completion). Later stages are appended as they are implemented.
STAGES: list[tuple[ClipStage, Stage, float]] = [
    (ClipStage.extracting_audio, stage_extract_audio, 0.15),
]


async def _set(
    ctx: WorkerContext,
    clip_id: uuid.UUID,
    *,
    stage: ClipStage | None = None,
    status: ClipStatus | None = None,
    progress: float | None = None,
    error: str | None = None,
) -> None:
    async with ctx.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
        if clip is None:
            return
        if stage is not None:
            clip.stage = stage
        if status is not None:
            clip.status = status
        if progress is not None:
            clip.progress = round(progress, 3)
        clip.error = error
        await s.commit()


async def _set_job(ctx: WorkerContext, key: str, status: str, error: str | None = None) -> None:
    async with ctx.sessionmaker() as s:
        job = (await s.execute(select(Job).where(Job.idempotency_key == key))).scalar_one_or_none()
        if job is None:
            return
        now = datetime.now(UTC)
        job.status = status
        job.error = error
        if status == "running":
            job.started_at = now
        elif status in {"done", "failed"}:
            job.finished_at = now
        await s.commit()


async def process_clip(
    ctx: WorkerContext,
    clip_id: uuid.UUID,
    job_key: str,
    *,
    final_attempt: bool,
    stages: list[tuple[ClipStage, Stage, float]] | None = None,
) -> str:
    stages = stages if stages is not None else STAGES
    async with ctx.sessionmaker() as s:
        job = (
            await s.execute(select(Job).where(Job.idempotency_key == job_key))
        ).scalar_one_or_none()
        clip = await s.get(Clip, clip_id)
        if clip is None or job is None:
            log.info("job_skipped_missing", clip_id=str(clip_id))
            return "missing"
        if job.status == "done" or clip.status == ClipStatus.done:
            return "already_done"
        user_id, media_key, has_video = clip.user_id, clip.media_key, clip.has_video
        duration_ms = clip.duration_ms or 0

    await _set_job(ctx, job_key, "running")
    await _set(ctx, clip_id, status=ClipStatus.processing, progress=0.02)
    Path(ctx.settings.tmp_dir).mkdir(parents=True, exist_ok=True)
    current = ClipStage.queued
    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(dir=ctx.settings.tmp_dir) as tmp:
            workdir = Path(tmp)
            source = workdir / ("source" + Path(media_key).suffix)
            await ctx.storage.download_file(media_key, source)
            run = JobRun(clip_id, user_id, workdir, source, has_video, duration_ms)
            for stage, fn, done_progress in stages:
                current = stage
                await _set(ctx, clip_id, stage=stage)
                t0 = time.perf_counter()
                await fn(ctx, run)
                JOB_DURATION.labels(stage.value).observe(time.perf_counter() - t0)
                await _set(ctx, clip_id, progress=done_progress)
    except PermanentJobError as exc:
        JOB_FAILURES.labels(current.value).inc()
        log.warning("job_failed_permanent", clip_id=str(clip_id), stage=current, error=str(exc))
        await _set(ctx, clip_id, stage=ClipStage.failed, status=ClipStatus.failed, error=str(exc))
        await _set_job(ctx, job_key, "failed", str(exc))
        return "failed"
    except Exception as exc:
        JOB_FAILURES.labels(current.value).inc()
        msg = f"{current.value}: {type(exc).__name__}: {exc}"[:2000]
        if final_attempt:
            log.exception("job_failed_final", clip_id=str(clip_id), stage=current)
            await _set(ctx, clip_id, stage=ClipStage.failed, status=ClipStatus.failed, error=msg)
            await _set_job(ctx, job_key, "failed", msg)
            return "failed"
        log.warning("job_failed_retrying", clip_id=str(clip_id), stage=current, error=msg)
        await _set_job(ctx, job_key, "retrying", msg)
        raise
    JOB_DURATION.labels("total").observe(time.perf_counter() - started)
    JOBS_COMPLETED.inc()
    await _set(ctx, clip_id, stage=ClipStage.done, status=ClipStatus.done, progress=1.0)
    await _set_job(ctx, job_key, "done")
    log.info("job_done", clip_id=str(clip_id), seconds=round(time.perf_counter() - started, 2))
    return "done"
