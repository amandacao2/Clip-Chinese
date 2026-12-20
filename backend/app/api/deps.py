"""FastAPI dependencies shared by routers."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Literal

import structlog
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.core.ratelimit import Limit, hit
from app.core.security import decode_access_token, hash_token
from app.core.state import AppState
from app.models import User


def get_state(request: Request) -> AppState:
    state: AppState = request.app.state.resources
    return state


async def get_session(
    state: Annotated[AppState, Depends(get_state)],
) -> AsyncIterator[AsyncSession]:
    async with state.sessionmaker() as session:
        yield session


def get_app_settings(state: Annotated[AppState, Depends(get_state)]) -> Settings:
    return state.settings


StateDep = Annotated[AppState, Depends(get_state)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer" and token:
        return token.strip()
    return None


async def get_current_user(request: Request, state: StateDep, session: SessionDep) -> User:
    token = _bearer(request)
    if not token:
        raise UnauthorizedError()
    st = state.settings
    user_id = decode_access_token(token, st.jwt_secret.get_secret_value(), st.jwt_algorithm)
    if user_id is None:
        raise UnauthorizedError("Invalid or expired access token")
    user = await session.get(User, user_id)
    if user is None:
        raise UnauthorizedError("User no longer exists")
    structlog.contextvars.bind_contextvars(user_id=str(user.id))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


RateBucket = Literal["auth", "upload", "explain"]


def rate_limited(bucket: RateBucket) -> Callable[..., Awaitable[None]]:
    """Dependency factory: limit per client IP (auth) or per user/IP (upload)."""

    async def _dep(request: Request, state: StateDep) -> None:
        st = state.settings
        spec = {
            "auth": st.rate_limit_auth,
            "upload": st.rate_limit_upload,
            "explain": st.rate_limit_explain,
        }[bucket]
        who = _bearer(request) or (request.client.host if request.client else "unknown")
        key = f"{bucket}:{hash_token(who)[:32]}"
        await hit(state.redis, key, Limit.parse(spec))

    return _dep
