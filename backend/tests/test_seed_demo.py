from app.core.config import Settings
from app.core.state import AppState
from app.models import Clip, Job, User
from app.seed.demo import DEMO_TITLE, seed_demo
from pydantic import SecretStr
from sqlalchemy import func, select


async def test_demo_seed_is_skipped_without_password(
    settings: Settings, app_state: AppState
) -> None:
    await seed_demo(settings.model_copy(update={"demo_email": "nopass@clipzh.app"}))
    async with app_state.sessionmaker() as s:
        assert (
            await s.execute(select(User).where(User.email == "nopass@clipzh.app"))
        ).first() is None


async def test_demo_seed_creates_account_and_queues_clip_once(
    settings: Settings, app_state: AppState
) -> None:
    demo = settings.model_copy(
        update={
            "demo_email": "demo-seed@clipzh.app",
            "demo_password": SecretStr("demo-password-123"),
        }
    )
    await seed_demo(demo)
    await seed_demo(demo)  # idempotent
    async with app_state.sessionmaker() as s:
        user = (
            await s.execute(select(User).where(User.email == "demo-seed@clipzh.app"))
        ).scalar_one()
        clips = (await s.execute(select(Clip).where(Clip.user_id == user.id))).scalars().all()
        assert [c.title for c in clips] == [DEMO_TITLE]
        assert clips[0].has_video is True
        jobs = (await s.execute(select(func.count()).where(Job.clip_id == clips[0].id))).scalar()
        assert jobs == 1
