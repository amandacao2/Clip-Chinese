"""ASGI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.health import router as health_router
from app.api.v1 import router as v1_router
from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, install_error_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware
from app.core.state import AppState
from app.services.clips import remove_stale_uploads

log = get_logger(__name__)


def _serve_web(app: FastAPI, root: Path) -> None:
    """The built frontend, with index.html for the addresses its router handles."""
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise NotFoundError("Not found")
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root.resolve()):
            return FileResponse(file)
        # Not cached, so that an update shows without a hard refresh.
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.resources = await AppState.create(settings)
        try:
            await app.state.resources.storage.ensure_bucket()
        except Exception as exc:
            log.warning("bucket_check_failed", error=str(exc))
        remove_stale_uploads(settings.tmp_dir)
        log.info("startup", env=settings.env, version=__version__)
        try:
            yield
        finally:
            await app.state.resources.close()
            log.info("shutdown")

    app = FastAPI(
        title="Clip to Chinese API",
        version=__version__,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(v1_router, prefix="/api/v1")
    if settings.web_dir:
        _serve_web(app, Path(settings.web_dir))
    return app
