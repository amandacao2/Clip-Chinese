"""Process-wide resources created at startup and torn down at shutdown."""

from dataclasses import dataclass

from arq.connections import ArqRedis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.memory_redis import make_redis
from app.core.providers import ApiProviders, build_api_providers
from app.db.session import make_engine, make_sessionmaker
from app.providers.storage import Storage, make_storage


@dataclass
class AppState:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    redis: ArqRedis
    storage: Storage
    providers: ApiProviders

    @classmethod
    async def create(cls, settings: Settings) -> "AppState":
        engine = make_engine(settings)
        return cls(
            settings=settings,
            engine=engine,
            sessionmaker=make_sessionmaker(engine),
            redis=make_redis(settings.redis_url),
            storage=make_storage(settings),
            providers=build_api_providers(settings),
        )

    async def close(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()
