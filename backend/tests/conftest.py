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


MINIO_IMAGE = "chainguard/minio:latest"


@dataclass
class Infra:
    database_url: str
    redis_url: str
    s3_endpoint: str


@pytest.fixture(scope="session")
def infra() -> Iterator[Infra]:
    db_url = os.environ.get("CLIPZH_TEST_DATABASE_URL")
    redis_url = os.environ.get("CLIPZH_TEST_REDIS_URL")
    s3_endpoint = os.environ.get("CLIPZH_TEST_S3_ENDPOINT")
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
    if not s3_endpoint:
        from testcontainers.minio import MinioContainer

        mc = MinioContainer(MINIO_IMAGE)
        mc.start()
        containers.append(mc)
        s3_endpoint = f"http://{mc.get_container_host_ip()}:{mc.get_exposed_port(9000)}"
    env = {**os.environ, "CLIPZH_DATABASE_URL": db_url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
    )
    try:
        yield Infra(database_url=db_url, redis_url=redis_url, s3_endpoint=s3_endpoint)
    finally:
        for c in containers:
            c.stop()  # type: ignore[attr-defined]


@pytest.fixture(scope="session")
def settings(infra: Infra) -> Settings:
    return Settings(
        env="test",
        database_url=infra.database_url,
        redis_url=infra.redis_url,
        s3_endpoint_url=infra.s3_endpoint,
        s3_bucket="clipzh-test",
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


@pytest.fixture(scope="session", autouse=True)
async def reference_data(settings: Settings) -> None:
    """CC-CEDICT (bundled, ~120k entries) and a small HSK sample, loaded once per session
    before anything builds the process-wide segmenter."""
    import json

    from app.db.session import make_engine, make_sessionmaker
    from app.seed.reference import load_cedict, load_hsk, parse_hsk

    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        await load_cedict(s)
    async with sm() as s:
        data = json.loads((Path(__file__).parent / "data" / "hsk_sample.json").read_text())
        await load_hsk(s, parse_hsk(data))
    from app.providers.embeddings import HashingEmbedder
    from app.services.grammar_kb import seed_grammar
    from app.services.nlp import get_segmenter

    async with sm() as s:
        await seed_grammar(s, HashingEmbedder(settings.embedding_dim), await get_segmenter(s))
    await engine.dispose()


@pytest.fixture
async def app_state(settings: Settings) -> AsyncIterator[AppState]:
    state = await AppState.create(settings)
    await state.storage.ensure_bucket()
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


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *args], check=True)  # noqa: S603, S607


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Small synthetic media files generated with ffmpeg."""
    d = tmp_path_factory.mktemp("media")
    tone = ["-f", "lavfi", "-i", "sine=frequency=440:duration=3"]
    _ffmpeg(*tone, str(d / "tone.wav"))
    _ffmpeg(*tone, "-c:a", "libmp3lame", str(d / "tone.mp3"))
    _ffmpeg(*tone, "-c:a", "aac", str(d / "tone.m4a"))
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:d=3",
        *tone,
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(d / "clip.mp4"),
    )
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:d=3",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(d / "silent.mp4"),
    )
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=8", str(d / "long.wav"))
    (d / "notes.txt").write_text("not a video at all\n" * 100)
    return d
