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
    from app.workers.providers import load_providers

    return WorkerContext(
        settings,
        app_state.engine,
        app_state.sessionmaker,
        app_state.storage,
        load_providers(settings),
    )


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

    stages = [pipeline.STAGES[0], (ClipStage.transcribing, spy, 0.5)]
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


async def test_full_pipeline_with_fake_providers(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    from app.models import Segment

    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")
    assert await pipeline.process_clip(wctx, clip_id, key, final_attempt=False) == "done"
    async with app_state.sessionmaker() as s:
        segs = (
            (
                await s.execute(
                    select(Segment).where(Segment.clip_id == clip_id).order_by(Segment.idx)
                )
            )
            .scalars()
            .all()
        )
    assert len(segs) >= 1
    assert segs[0].text
    assert segs[0].asr_text == segs[0].text or segs[0].ocr_text
    assert [s.idx for s in segs] == list(range(len(segs)))


async def test_pipeline_merges_ocr_captions(
    wctx: WorkerContext, app_state: AppState, media_dir: Path
) -> None:
    from app.models import Segment, SegmentSource
    from app.providers.asr import FakeAsr
    from app.providers.ocr import FakeOcr, OcrLine

    box = (0.3, 0.6, 0.7, 0.75)
    # 3 s clip at 2.5 fps -> ~8 frames; the caption is visible for the whole first second.
    wctx.providers["asr"] = FakeAsr(["今天天汽很好", "我们出去玩吧"])
    wctx.providers["ocr"] = FakeOcr([[OcrLine("今天天气很好", 0.97, box)] for _ in range(3)])
    clip_id, key = await make_clip(app_state, media_dir / "clip.mp4")
    assert await pipeline.process_clip(wctx, clip_id, key, final_attempt=False) == "done"
    async with app_state.sessionmaker() as s:
        segs = (
            (
                await s.execute(
                    select(Segment).where(Segment.clip_id == clip_id).order_by(Segment.idx)
                )
            )
            .scalars()
            .all()
        )
    assert segs[0].text == "今天天气很好"
    assert segs[0].source == SegmentSource.merged
    assert segs[0].asr_text == "今天天汽很好"
    assert segs[1].source == SegmentSource.asr
