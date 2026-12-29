"""The whole app on one computer, without Docker: `python -m app.local`, or `./start.sh`.

One process serves the web app and the API and processes clips. Postgres comes as a Python
package and runs as a small child process; the queue lives in memory, since the database knows
which clips are unfinished; media is kept in a folder. Everything is stored in `~/.clip-chinese`
(CLIPZH_HOME). Any CLIPZH_* setting can still be set in the environment.
"""

import asyncio
import contextlib
import logging
import os
import platform
import secrets
import socket
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
WEB = BACKEND.parent / "frontend" / "dist"
PORT = int(os.environ.get("CLIPZH_PORT", "8080"))


def home() -> Path:
    path = Path(os.environ.get("CLIPZH_HOME", "~/.clip-chinese")).expanduser()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _secret(path: Path) -> str:
    """The key that signs logins, made on the first start."""
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


def configure(database_url: str) -> None:
    """Defaults for one computer. Has to run before `get_settings` is first used."""
    mac = sys.platform == "darwin" and platform.machine() == "arm64"
    base = home()
    url = f"http://localhost:{PORT}"
    defaults = {
        "ENV": "prod",
        "LOG_JSON": "false",
        "LOG_LEVEL": "INFO",
        "JWT_SECRET": _secret(base / "secret"),
        "PUBLIC_BASE_URL": url,
        "CORS_ORIGINS": url,
        "REDIS_URL": "memory://",
        "MEDIA_DIR": str(base / "media"),
        "WEB_DIR": str(WEB),
        "TMP_DIR": str(base / "tmp"),
        "MODEL_CACHE_DIR": str(base / "models"),
        "DB_POOL_SIZE": "5",
        "ASR_PROVIDER": "mlx" if mac else "faster_whisper",
        "OCR_PROVIDER": "apple" if sys.platform == "darwin" else "tesseract",
        "LLM_PROVIDER": "ollama",
        "LLM_BASE_URL": "http://localhost:11434",
        "LLM_MODEL": "qwen2.5:3b",
        "LLM_TIMEOUT_S": "120",
        "EMBEDDING_PROVIDER": "ollama",
        "EMBEDDING_BASE_URL": "http://localhost:11434",
        "EMBEDDING_MODEL": "bge-m3",
    }
    for name, value in defaults.items():
        os.environ.setdefault(f"CLIPZH_{name}", value)
    os.environ["CLIPZH_DATABASE_URL"] = database_url


@contextlib.contextmanager
def database() -> Iterator[str]:
    """Run Postgres for as long as the block does. Yields its URL without a driver."""
    from pixeltable_pgserver.postgres_server import get_server

    server = get_server(home() / "postgres")
    try:
        yield server.get_uri()
    finally:
        server.cleanup()


def with_driver(uri: str) -> str:
    return uri.replace("postgresql://", "postgresql+asyncpg://", 1)


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config()  # no file, so alembic leaves logging alone
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")


async def run() -> None:
    import uvicorn
    from fastapi import FastAPI

    from app.core.logging import get_logger
    from app.main import create_app

    # Leave the steps of each clip and the problems in the window, not every request.
    for noisy in (
        "http",
        "httpx",
        "httpx2",
        "huggingface_hub",
        "arq.worker",
        "pixeltable_pgserver",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log = get_logger("app.local")
    app = create_app()
    serve = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with serve(app):
            tasks = [asyncio.create_task(_keep_trying(job, log)) for job in (_work, _seed_grammar)]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    app.router.lifespan_context = lifespan
    # Only this computer can connect.
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    config.timeout_graceful_shutdown = 5
    print(f"\n  Clip to Chinese is running. Open http://localhost:{PORT}")
    print("  Keep this window open. Press Ctrl+C to stop.\n", flush=True)
    await uvicorn.Server(config).serve()


async def _keep_trying(job, log) -> None:  # type: ignore[no-untyped-def]
    """Run a background job; when it fails (Ollama or the network is down), try again."""
    while True:
        try:
            await job()
            return
        except Exception as exc:
            log.warning("retrying_in_30s", job=job.__name__.strip("_"), error=str(exc))
            await asyncio.sleep(30)


async def _seed_grammar() -> None:
    from app.seed.__main__ import seed_grammar_kb

    await seed_grammar_kb(force=False)


async def _work() -> None:
    from arq.worker import Worker

    from app.core.memory_redis import make_redis
    from app.workers import main as worker_main

    settings = worker_main.settings
    redis = make_redis(settings.redis_url)
    jobs = worker_main.WorkerSettings

    async def on_startup(ctx: dict[str, object]) -> None:
        await worker_main.open_context(ctx)
        await worker_main.restart_unfinished(ctx)

    worker = Worker(
        jobs.functions,
        cron_jobs=jobs.cron_jobs,
        redis_pool=redis,
        on_startup=on_startup,
        on_shutdown=worker_main.shutdown,
        handle_signals=False,
        max_jobs=jobs.max_jobs,
        job_timeout=jobs.job_timeout,
        max_tries=jobs.max_tries,
        keep_result=jobs.keep_result,
    )
    try:
        await worker.async_run()
    finally:
        await worker.close()


def port_in_use() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main() -> None:
    if port_in_use():
        sys.exit(
            f"Something is already running at http://localhost:{PORT}. If it is the Docker "
            "version, stop it with `docker compose down`; if it is this app, it is already open."
        )
    # Adds ffmpeg to PATH unless it is installed; the first time, it is downloaded.
    import static_ffmpeg

    static_ffmpeg.add_paths(weak=True)
    with database() as uri:
        configure(with_driver(uri))
        migrate()
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run())
        print("Stopped.")


if __name__ == "__main__":
    main()
