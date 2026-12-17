"""Authentication endpoints. Refresh tokens are also set as an httpOnly cookie."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status

from app.api.deps import CurrentUser, SessionDep, SettingsDep, rate_limited
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut, UserPatch
from app.services.auth import AuthService, TokenPair

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "clipzh_refresh"
_limit = [Depends(rate_limited("auth"))]


def _set_cookie(resp: Response, settings: Settings, pair: TokenPair) -> TokenOut:
    resp.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        max_age=settings.refresh_token_ttl_s,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
    )
    return TokenOut(
        access_token=pair.access_token,
        expires_in=pair.expires_in,
        refresh_token=pair.refresh_token,
    )


@router.post(
    "/register", status_code=status.HTTP_201_CREATED, response_model=TokenOut, dependencies=_limit
)
async def register(
    body: RegisterIn, response: Response, session: SessionDep, settings: SettingsDep
) -> TokenOut:
    _, pair = await AuthService(session, settings).register(body.email, body.password)
    return _set_cookie(response, settings, pair)


@router.post("/login", response_model=TokenOut, dependencies=_limit)
async def login(
    body: LoginIn, response: Response, session: SessionDep, settings: SettingsDep
) -> TokenOut:
    pair = await AuthService(session, settings).login(body.email, body.password)
    return _set_cookie(response, settings, pair)


@router.post("/refresh", response_model=TokenOut, dependencies=_limit)
async def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    body: RefreshIn | None = None,
    cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> TokenOut:
    token = (body.refresh_token if body else None) or cookie
    if not token:
        raise UnauthorizedError("Missing refresh token")
    pair = await AuthService(session, settings).refresh(token)
    return _set_cookie(response, settings, pair)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    body: RefreshIn | None = None,
    cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> None:
    token = (body.refresh_token if body else None) or cookie
    if token:
        await AuthService(session, settings).logout(token)
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    body: UserPatch, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> UserOut:
    user = await AuthService(session, settings).update_prefs(user, body.script_pref)
    return UserOut.model_validate(user)
