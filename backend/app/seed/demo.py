"""Demo account with one clip, processed by the worker like any upload."""

from pathlib import Path

from arq.connections import ArqRedis
from fastapi import UploadFile
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.session import make_engine, make_sessionmaker
from app.models import Clip, User
from app.providers.storage import ObjectStorage
from app.services.auth import AuthService
from app.services.clips import ClipService

log = get_logger(__name__)
DEMO_CLIP = Path(__file__).resolve().parent.parent / "resources" / "demo" / "hotpot-night.mp4"
DEMO_TITLE = "Demo: hot pot night (火锅之夜)"


async def seed_demo(settings: Settings) -> None:
    if not settings.demo_password:
        log.info("demo_skipped", reason="CLIPZH_DEMO_PASSWORD is not set")
        return
    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    redis = ArqRedis.from_url(settings.redis_url)
    storage = ObjectStorage(settings)
    try:
        await storage.ensure_bucket()
        async with sm() as s:
            user = (
                await s.execute(select(User).where(User.email == settings.demo_email))
            ).scalar_one_or_none()
            if user is None:
                user, _ = await AuthService(s, settings).register(
                    settings.demo_email, settings.demo_password.get_secret_value()
                )
                log.info("demo_user_created", email=settings.demo_email)
            clips = (
                await s.execute(select(func.count()).where(Clip.user_id == user.id))
            ).scalar_one()
            if clips:
                log.info("demo_clip_exists")
                return
            with DEMO_CLIP.open("rb") as fh:
                upload = UploadFile(fh, filename=DEMO_CLIP.name, size=DEMO_CLIP.stat().st_size)
                results = await ClipService(s, settings, storage, redis).upload(
                    user, upload, DEMO_TITLE, upload.size
                )
            log.info("demo_clip_queued", clip_id=str(results[0].clip.id))
    finally:
        await redis.aclose()
        await engine.dispose()
