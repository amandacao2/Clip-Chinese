import uuid
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.models import Clip, ClipStage, ClipStatus, Job, User
from app.services import pipeline
from app.services.pipeline import JobRun, PermanentJobError
from app.workers.context import WorkerContext
from sqlalchemy import select


@pytest.fixture
def wctx(app_state: AppState, settings: Settings) -> WorkerContext:
    return WorkerContext(settings, app_state.engine, app_state.sessionmaker, app_state.storage)


async def make_clip(app_state: AppState, path: Path, ext: str = "mp4") -> tuple[uuid.UUID, str]:
    async with app_state.sessionmaker() as s:
        user = User(email=f"{uuid.uuid4().hex}@x.com", password_hash="x")
        s.add(user)
        await s.flush()
        clip_id = uuid.uuid4()
        key = f"users/{user.id}/clips/{clip_id}/source.{ext}"
        await app_state.storage.upload_file(path, key, "video/mp4")
        s.add(
            Clip(
                id=clip_id,
                user_id=user.id,
                title="t",
                original_filename=f"a.{ext}",
                content_type="video/mp4",
                size_bytes=path.stat().st_size,
                sha256="0" * 64,
                media_key=key,
                has_video=True,
                duration_ms=3000,
                attempts=1,
            )
        )
        await s.flush()
        job_key = f"clip:{clip_id}:1"
        s.add(Job(clip_id=clip_id, kind="process", idempotency_key=job_key))
        await s.commit()
    return clip_id, job_key


async def test_pipeline_extracts_audio_and_is_idempotent(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")
    seen: list[ClipStage] = []

    async def spy(ctx: WorkerContext, run: JobRun) -> None:
        assert run.wav is not None and run.wav.exists()
        seen.append(ClipStage.transcribing)

    stages = [*pipeline.STAGES, (ClipStage.transcribing, spy, 0.5)]
    assert (
        await pipeline.process_clip(wctx, clip_id, key, final_attempt=False, stages=stages)
        == "done"
    )
    async with app_state.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
        job = (await s.execute(select(Job).where(Job.idempotency_key == key))).scalar_one()
    assert clip is not None and clip.status == ClipStatus.done and clip.progress == 1.0
    assert clip.audio_key and await app_state.storage.exists(clip.audio_key)
    assert job.status == "done" and job.finished_at is not None
    assert seen == [ClipStage.transcribing]
    # Re-delivery of the same job is a no-op.
    assert await pipeline.process_clip(wctx, clip_id, key, final_attempt=False) == "already_done"
    assert len(seen) == 1


async def test_pipeline_permanent_failure(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")

    async def boom(ctx: WorkerContext, run: JobRun) -> None:
        raise PermanentJobError("no speech found")

    stages = [(ClipStage.transcribing, boom, 0.5)]
    assert (
        await pipeline.process_clip(wctx, clip_id, key, final_attempt=False, stages=stages)
        == "failed"
    )
    async with app_state.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
    assert clip is not None and clip.status == ClipStatus.failed
    assert clip.stage == ClipStage.failed and clip.error == "no speech found"


async def test_pipeline_transient_failure_retries_then_fails(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")

    async def flaky(ctx: WorkerContext, run: JobRun) -> None:
        raise ConnectionError("db went away")

    stages = [(ClipStage.ocr, flaky, 0.5)]
    with pytest.raises(ConnectionError):
        await pipeline.process_clip(wctx, clip_id, key, final_attempt=False, stages=stages)
    async with app_state.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
    assert clip is not None and clip.status == ClipStatus.processing
    result = await pipeline.process_clip(wctx, clip_id, key, final_attempt=True, stages=stages)
    assert result == "failed"
    async with app_state.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
    assert (
        clip is not None
        and clip.error is not None
        and clip.error.startswith("ocr: ConnectionError")
    )


async def test_pipeline_corrupt_media_is_permanent(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    clip_id, key = await make_clip(app_state, media_dir / "notes.txt")
    assert await pipeline.process_clip(wctx, clip_id, key, final_attempt=False) == "failed"
    async with app_state.sessionmaker() as s:
        clip = await s.get(Clip, clip_id)
    assert clip is not None and clip.error is not None
    assert clip.error.startswith("Audio extraction failed")
