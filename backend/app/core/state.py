"""Process-wide resources created at startup and torn down at shutdown."""

from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.session import make_engine, make_sessionmaker


@dataclass
class AppState:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    redis: Redis

    @classmethod
    def create(cls, settings: Settings) -> "AppState":
        engine = make_engine(settings)
        return cls(
            settings=settings,
            engine=engine,
            sessionmaker=make_sessionmaker(engine),
            redis=Redis.from_url(settings.redis_url, decode_responses=False),
        )

    async def close(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()
