"""The parts that replace Docker services in the local app (app/local.py)."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.memory_redis import MEMORY_URL, make_redis
from app.core.ratelimit import Limit, hit
from app.main import create_app
from app.providers.storage import FolderStorage, ObjectStorage, make_storage
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def folder_settings(settings: Settings, tmp_path: Path) -> Settings:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<div id=root></div>")
    (web / "assets" / "a.js").write_text("1")
    return settings.model_copy(
        update={"media_dir": str(tmp_path / "media"), "web_dir": str(web), "redis_url": MEMORY_URL}
    )


async def test_folder_storage(folder_settings: Settings, tmp_path: Path) -> None:
    storage = make_storage(folder_settings)
    assert isinstance(storage, FolderStorage)
    src = tmp_path / "f.txt"
    src.write_text("hello")
    await storage.upload_file(src, "users/1/clips/2/a.txt", "text/plain")
    await storage.upload_file(src, "users/1/clips/3/b.txt", "text/plain")
    assert await storage.get_bytes("users/1/clips/2/a.txt") == b"hello"
    await storage.download_file("users/1/clips/2/a.txt", tmp_path / "copy.txt")
    assert (tmp_path / "copy.txt").read_text() == "hello"
    assert await storage.delete_prefix("users/1/clips/2/") == 1
    assert not await storage.exists("users/1/clips/2/a.txt")
    assert await storage.delete_prefix("users/1/clips/3/b.txt") == 1
    assert await storage.delete_prefix("users/1/clips/3/b.txt") == 0
    for bad in ("../secret", "/etc/passwd", "", "users/../.."):
        with pytest.raises(ValueError, match="invalid key"):
            await storage.delete_prefix(bad)


async def test_media_needs_a_valid_signature(folder_settings: Settings, tmp_path: Path) -> None:
    pytest.importorskip("fakeredis")
    app = create_app(folder_settings)
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        storage = app.state.resources.storage
        src = tmp_path / "f.txt"
        src.write_text("hello world")
        for key in ("users/1/a.txt", "users/2/b.txt"):
            await storage.upload_file(src, key, "text/plain")
        url = storage.presign_get("users/1/a.txt")
        assert (await c.get(url)).text == "hello world"
        part = await c.get(url, headers={"Range": "bytes=0-4"})
        assert (part.status_code, part.text) == (206, "hello")
        assert (await c.get(url.replace("users/1/a", "users/2/b"))).status_code == 404
        assert (await c.get(url.replace("expires=", "expires=9"))).status_code == 404
        storage.ttl = -1
        assert (await c.get(storage.presign_get("users/1/a.txt"))).status_code == 404

        # The web app, including addresses that only its own router knows.
        for path in ("/", "/clips/123", "/assets/a.js"):
            assert (await c.get(path)).status_code == 200
        assert (await c.get("/api/v1/nope")).status_code == 404
        assert (await c.get("/healthz")).json() == {"status": "ok"}


async def test_memory_queue() -> None:
    pytest.importorskip("fakeredis")
    from arq.worker import Worker, func

    ran: list[str] = []

    async def job(ctx: dict[str, object], name: str) -> None:
        ran.append(name)

    redis = make_redis(MEMORY_URL)
    await redis.flushdb()
    assert await redis.enqueue_job("job", "a", _job_id="1") is not None
    assert await redis.enqueue_job("job", "a", _job_id="1") is None
    # Every connection sees the same data, like the API and the worker do.
    worker = Worker(
        [func(job, name="job")],
        redis_pool=make_redis(MEMORY_URL),
        burst=True,
        handle_signals=False,
        poll_delay=0.01,
    )
    await worker.main()
    assert ran == ["a"]
    await hit(redis, "k", Limit(2, 60))
    await redis.flushdb()


async def test_import_from_docker(
    settings: Settings,
    app_state: object,
    media_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Load a dump of the test database, with an unfinished clip in it, into the local one."""
    pytest.importorskip("pixeltable_pgserver")
    if shutil.which("pg_dump") is None:
        pytest.skip("needs pg_dump")
    from app import import_docker, local

    from tests.test_pipeline import make_clip

    clip_id, _ = await make_clip(app_state, media_dir / "clip.mp4")  # type: ignore[arg-type]
    url = settings.database_url.replace("+asyncpg", "")
    dump = subprocess.run(  # noqa: ASYNC221, S603
        ["pg_dump", url, "--data-only", "--schema=public", "--exclude-table=alembic_version"],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout
    monkeypatch.setenv("CLIPZH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLIPZH_DATABASE_URL", "")
    with local.database() as uri:
        subprocess.run(  # noqa: ASYNC221
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=local.BACKEND,
            env={**os.environ, "CLIPZH_DATABASE_URL": local.with_driver(uri)},
            check=True,
        )
        import_docker.load_dump(uri, b"\\restrict abc\n" + dump + b"\n\\unrestrict abc\n")
        row = import_docker._psql(
            uri,
            "-c",
            "SELECT c.id, c.status, j.idempotency_key, (SELECT count(*) > 0 FROM grammar_points) "
            "FROM clips c JOIN jobs j ON j.clip_id = c.id",
        )
        assert row == f"{clip_id}|queued|clip:{clip_id}:1|t"
        similar = "SELECT word_similarity('越来越好', '天气越来越好了') > word_similarity('越来越好', '你好')"
        assert import_docker._psql(uri, "-c", similar) == "t"


async def test_object_storage_is_the_default(settings: Settings) -> None:
    storage = make_storage(settings)
    assert isinstance(storage, ObjectStorage)
    assert isinstance(await storage.list_keys(), list)
