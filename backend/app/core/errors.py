"""RFC 9457 problem+json errors."""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

PROBLEM_JSON = "application/problem+json"
log = get_logger(__name__)


class AppError(Exception):
    """Domain error rendered as problem+json."""

    status: int = 400
    type_: str = "about:blank"
    title: str | None = None

    def __init__(
        self,
        detail: str | None = None,
        *,
        status: int | None = None,
        type_: str | None = None,
        title: str | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or "")
        self.detail = detail
        if status is not None:
            self.status = status
        if type_ is not None:
            self.type_ = type_
        if title is not None:
            self.title = title
        self.extra = extra or {}
        self.headers = headers or {}


class NotFoundError(AppError):
    status = 404
    type_ = "/problems/not-found"


class ConflictError(AppError):
    status = 409
    type_ = "/problems/conflict"


class UnauthorizedError(AppError):
    status = 401
    type_ = "/problems/unauthorized"

    def __init__(self, detail: str | None = "Authentication required", **kw: Any) -> None:
        kw.setdefault("headers", {"WWW-Authenticate": "Bearer"})
        super().__init__(detail, **kw)


class ForbiddenError(AppError):
    status = 403
    type_ = "/problems/forbidden"


class ValidationFailedError(AppError):
    status = 422
    type_ = "/problems/validation"


class PayloadTooLargeError(AppError):
    status = 413
    type_ = "/problems/payload-too-large"


class UnsupportedMediaError(AppError):
    status = 415
    type_ = "/problems/unsupported-media"


class RateLimitedError(AppError):
    status = 429
    type_ = "/problems/rate-limited"


class UpstreamError(AppError):
    status = 502
    type_ = "/problems/upstream"


def problem(
    request: Request,
    status: int,
    *,
    type_: str = "about:blank",
    title: str | None = None,
    detail: str | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": type_,
        "title": title or HTTPStatus(status).phrase,
        "status": status,
        "instance": request.url.path,
    }
    if detail:
        body["detail"] = detail
    rid = getattr(request.state, "request_id", None)
    if rid:
        body["request_id"] = rid
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return problem(
            request,
            exc.status,
            type_=exc.type_,
            title=exc.title,
            detail=exc.detail,
            extra=exc.extra,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return problem(
            request,
            exc.status_code,
            detail=str(exc.detail) if exc.detail else None,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return problem(
            request,
            422,
            type_="/problems/validation",
            detail="Request validation failed",
            extra={"errors": errors},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", path=request.url.path)
        return problem(request, 500, type_="/problems/internal", detail="Internal server error")
