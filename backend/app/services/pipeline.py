"""Clip processing pipeline run by background workers.

Idempotent: a job whose clip is already done (or being processed by another worker)
is a no-op, and every stage overwrites its own outputs, so a retry after a crash
starts cleanly.
"""

import asyncio
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update

from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.core.metrics import JOB_DURATION, JOB_FAILURES, JOBS_COMPLETED
from app.models import Card, Clip, ClipStage, ClipStatus, Job, Segment
from app.providers.asr import AsrProvider, AsrSegment
from app.providers.ocr import OcrLine, OcrProvider
from app.services.dictionary import Dictionary
from app.services.media import MediaError, extract_audio, extract_frames
from app.services.merge import merge
from app.services.nlp import analyze_segments, get_segmenter
from app.services.ocr_track import OcrSegment, track
from app.services.transcript import SegmentDraft, replace_segments
from app.services.translate import BATCH, translate_batch
from app.workers.context import WorkerContext

log = get_logger(__name__)
OCR_BATCH = 8  # frames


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


async def stage_transcribe(ctx: WorkerContext, run: JobRun) -> None:
    assert run.wav is not None, "extract_audio must run first"
    asr: AsrProvider = ctx.providers["asr"]
    # Model inference is blocking; keep the event loop (and heartbeats) responsive.
    async with ctx.inference:
        segments = await asyncio.to_thread(asr.transcribe, run.wav)
    run.artifacts["asr"] = segments
    log.info("asr_done", segments=len(segments), provider=asr.name)


async def stage_ocr(ctx: WorkerContext, run: JobRun) -> None:
    ocr: OcrProvider = ctx.providers["ocr"]
    if not run.has_video or ocr.name == "none":
        run.artifacts["ocr"] = []
        return
    fps = ctx.settings.ocr_fps
    try:
        frames = await extract_frames(
            run.source,
            run.workdir / "frames",
            fps,
            ctx.settings.ocr_band,
            ctx.settings.ocr_max_width,
        )
    except MediaError as exc:
        log.warning("frame_extraction_failed", error=str(exc))
        run.artifacts["ocr"] = []
        return
    # A running thread can't be cancelled, so read in short batches: a job that times out or
    # a worker that stops leaves at most one batch running, and progress keeps moving.
    lines: list[list[OcrLine]] = []
    for i in range(0, len(frames), OCR_BATCH):
        async with ctx.inference:
            lines += await asyncio.to_thread(ocr.read, frames[i : i + OCR_BATCH])
        await _set(ctx, run.clip_id, progress=0.45 + 0.15 * len(lines) / len(frames))
    segments = track(lines, fps, run.duration_ms)
    run.artifacts["ocr"] = segments
    log.info("ocr_done", frames=len(frames), segments=len(segments), provider=ocr.name)


async def stage_merge(ctx: WorkerContext, run: JobRun) -> None:
    asr: list[AsrSegment] = run.artifacts.get("asr", [])  # type: ignore[assignment]
    ocr: list[OcrSegment] = run.artifacts.get("ocr", [])  # type: ignore[assignment]
    drafts: list[SegmentDraft] = merge(asr, ocr)
    if not drafts:
        raise PermanentJobError("No Mandarin speech was detected in this clip")
    async with ctx.sessionmaker() as s:
        await replace_segments(s, run.clip_id, run.user_id, drafts)
        await s.commit()
    run.artifacts["segments"] = len(drafts)


async def stage_analyze(ctx: WorkerContext, run: JobRun) -> None:
    async with ctx.sessionmaker() as s:
        segments = list(
            (
                await s.execute(
                    select(Segment).where(Segment.clip_id == run.clip_id).order_by(Segment.idx)
                )
            ).scalars()
        )
        segmenter = await get_segmenter(ctx.settings)
        await analyze_segments(
            s,
            segments,
            segmenter,
            Dictionary(ctx.settings.cedict_path),
        )
        await s.commit()


async def reanalyze_segment(ctx: WorkerContext, segment_id: uuid.UUID) -> str:
    """Re-run analysis for one edited segment only."""
    async with ctx.sessionmaker() as s:
        seg = await s.get(Segment, segment_id)
        if seg is None:
            return "missing"
        segmenter = await get_segmenter(ctx.settings)
        await analyze_segments(
            s,
            [seg],
            segmenter,
            Dictionary(ctx.settings.cedict_path),
        )
        clip_id = seg.clip_id
        await s.commit()
    await translate_clip(ctx, clip_id)
    return "done"


async def translate_clip(ctx: WorkerContext, clip_id: uuid.UUID) -> str:
    """Fill in the translations and sentence vectors a clip is still missing.

    Runs after the clip can be opened, and saves every batch: when the LLM is slow or down,
    only the missing lines are done again later, never the transcript.
    """
    try:
        while await _translate_next(ctx, clip_id):
            pass
        while await _embed_next(ctx, clip_id):
            pass
    except UpstreamError as exc:
        log.warning("translation_postponed", clip_id=str(clip_id), error=str(exc))
        return "postponed"
    return "done"


async def _translate_next(ctx: WorkerContext, clip_id: uuid.UUID) -> bool:
    missing = (
        select(Segment.id, Segment.text)
        .where(Segment.clip_id == clip_id, Segment.translation.is_(None))
        .order_by(Segment.idx)
        .limit(BATCH)
    )
    async with ctx.inference:
        async with ctx.sessionmaker() as s:
            rows = (await s.execute(missing)).all()
        if not rows:
            return False
        translations = await translate_batch(ctx.providers["llm"], [text for _, text in rows])
    async with ctx.sessionmaker() as s:
        for (seg_id, text), translation in zip(rows, translations, strict=True):
            # The text is compared because the user may have edited the line meanwhile.
            unchanged = (Segment.id == seg_id, Segment.text == text)
            await s.execute(update(Segment).where(*unchanged).values(translation=translation))
            # Cards made before the translation was ready.
            await s.execute(
                update(Card)
                .where(Card.segment_id == seg_id, Card.sentence == text, Card.translation.is_(None))
                .values(translation=translation)
            )
        await s.commit()
    return True


async def _embed_next(ctx: WorkerContext, clip_id: uuid.UUID) -> bool:
    missing = (
        select(Segment.id, Segment.text)
        .where(Segment.clip_id == clip_id, Segment.embedding.is_(None))
        .limit(ctx.settings.embedding_batch_size)
    )
    async with ctx.inference:
        async with ctx.sessionmaker() as s:
            rows = (await s.execute(missing)).all()
        if not rows:
            return False
        vectors = await ctx.providers["embedder"].embed([text for _, text in rows])
    async with ctx.sessionmaker() as s:
        for (seg_id, text), vector in zip(rows, vectors, strict=True):
            unchanged = (Segment.id == seg_id, Segment.text == text)
            await s.execute(update(Segment).where(*unchanged).values(embedding=vector))
        await s.commit()
    return True


# (stage, function, progress at completion)
STAGES: list[tuple[ClipStage, Stage, float]] = [
    (ClipStage.extracting_audio, stage_extract_audio, 0.15),
    (ClipStage.transcribing, stage_transcribe, 0.45),
    (ClipStage.ocr, stage_ocr, 0.6),
    (ClipStage.merging, stage_merge, 0.7),
    (ClipStage.analyzing, stage_analyze, 0.95),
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
                seconds = time.perf_counter() - t0
                JOB_DURATION.labels(stage.value).observe(seconds)
                log.info("stage_done", stage=stage.value, seconds=round(seconds, 1))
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
