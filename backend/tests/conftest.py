"""Shared fixtures.

Integration tests run against real Postgres (pgvector) and Redis. By default they are
started with testcontainers; set CLIPZH_TEST_DATABASE_URL / CLIPZH_TEST_REDIS_URL to
point at an existing stack instead (e.g. `docker compose up postgres redis`).
"""

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.main import create_app
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]


@dataclass
class Infra:
    database_url: str
    redis_url: str


@pytest.fixture(scope="session")
def infra() -> Iterator[Infra]:
    db_url = os.environ.get("CLIPZH_TEST_DATABASE_URL")
    redis_url = os.environ.get("CLIPZH_TEST_REDIS_URL")
    containers: list[object] = []
    if not db_url:
        from testcontainers.postgres import PostgresContainer

        pg = PostgresContainer("pgvector/pgvector:pg16", driver="asyncpg")
        pg.start()
        containers.append(pg)
        db_url = pg.get_connection_url()
    if not redis_url:
        from testcontainers.redis import RedisContainer

        rc = RedisContainer("redis:7-alpine")
        rc.start()
        containers.append(rc)
        redis_url = f"redis://{rc.get_container_host_ip()}:{rc.get_exposed_port(6379)}/0"
    env = {**os.environ, "CLIPZH_DATABASE_URL": db_url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
    )
    try:
        yield Infra(database_url=db_url, redis_url=redis_url)
    finally:
        for c in containers:
            c.stop()  # type: ignore[attr-defined]


@pytest.fixture(scope="session")
def settings(infra: Infra) -> Settings:
    return Settings(
        env="test",
        database_url=infra.database_url,
        redis_url=infra.redis_url,
        log_json=False,
        log_level="WARNING",
        db_pool_size=5,
        asr_provider="fake",
        ocr_provider="fake",
        llm_provider="fake",
        embedding_provider="fake",
        rate_limit_auth="1000/60",
        rate_limit_upload="1000/60",
    )


USER_TABLES = (
    "review_logs, cards, explanations, vocab, tokens, segments, jobs, clips, refresh_tokens, users"
)


@pytest.fixture
async def app_state(settings: Settings) -> AsyncIterator[AppState]:
    state = AppState.create(settings)
    async with state.engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {USER_TABLES} CASCADE"))
    await state.redis.flushdb()
    try:
        yield state
    finally:
        await state.close()


@pytest.fixture
async def session(app_state: AppState) -> AsyncIterator[AsyncSession]:
    async with app_state.sessionmaker() as s:
        yield s


@pytest.fixture
async def client(settings: Settings, app_state: AppState) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c,
    ):
        yield c


@pytest.fixture
async def raw_engine(infra: Infra) -> AsyncIterator[object]:
    engine = create_async_engine(infra.database_url)
    yield engine
    await engine.dispose()
