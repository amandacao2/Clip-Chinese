from datetime import UTC, datetime, timedelta

import pytest
from app.core.ratelimit import Limit
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from httpx import AsyncClient

PW = "correct horse battery"


def test_password_hash_roundtrip() -> None:
    h = hash_password("s3cret-pass")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "s3cret-pass")
    assert not verify_password(h, "wrong")
    assert not verify_password(None, "dummy-password-for-timing")


def test_access_token_expiry() -> None:
    import uuid

    uid = uuid.uuid4()
    tok = create_access_token(uid, "k" * 32, "HS256", 60)
    assert decode_access_token(tok, "k" * 32, "HS256") == uid
    assert decode_access_token(tok, "other" * 8, "HS256") is None
    old = create_access_token(
        uid, "k" * 32, "HS256", 60, now=datetime.now(UTC) - timedelta(hours=1)
    )
    assert decode_access_token(old, "k" * 32, "HS256") is None


def test_limit_parse() -> None:
    assert Limit.parse("10/60") == Limit(10, 60)
    assert Limit.parse("5") == Limit(5, 60)


REG = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"


async def test_register_login_me(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register", json={"email": "A@Example.com", "password": PW}
    )
    assert resp.status_code == 201
    assert "clipzh_refresh" in resp.headers["set-cookie"]
    assert "HttpOnly" in resp.headers["set-cookie"]
    resp = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PW})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"
    assert me.json()["script_pref"] == "simplified"


async def test_duplicate_email_conflict(client: AsyncClient) -> None:
    body = {"email": "dup@example.com", "password": PW}
    assert (await client.post("/api/v1/auth/register", json=body)).status_code == 201
    resp = await client.post("/api/v1/auth/register", json=body)
    assert resp.status_code == 409
    assert resp.headers["content-type"] == "application/problem+json"


async def test_bad_credentials(client: AsyncClient) -> None:
    await client.post("/api/v1/auth/register", json={"email": "b@example.com", "password": PW})
    resp = await client.post(
        "/api/v1/auth/login", json={"email": "b@example.com", "password": "nope"}
    )
    assert resp.status_code == 401
    resp = await client.post("/api/v1/auth/login", json={"email": "x@example.com", "password": PW})
    assert resp.status_code == 401


@pytest.mark.parametrize(
    "body",
    [{"email": "not-an-email", "password": PW}, {"email": "c@example.com", "password": "short"}],
)
async def test_register_validation(client: AsyncClient, body: dict[str, str]) -> None:
    resp = await client.post("/api/v1/auth/register", json=body)
    assert resp.status_code == 422
    assert resp.json()["errors"]


async def test_me_requires_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer junk"})
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_refresh_rotation_and_reuse_detection(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register", json={"email": "r@example.com", "password": PW}
    )
    first = resp.json()["refresh_token"]
    client.cookies.clear()
    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert r2.status_code == 200
    second = r2.json()["refresh_token"]
    assert second != first
    client.cookies.clear()
    # Replaying the rotated token revokes the whole family, including `second`.
    reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert reuse.status_code == 401
    client.cookies.clear()
    after = await client.post("/api/v1/auth/refresh", json={"refresh_token": second})
    assert after.status_code == 401


async def test_refresh_via_cookie_and_logout(client: AsyncClient) -> None:
    await client.post("/api/v1/auth/register", json={"email": "c@example.com", "password": PW})
    resp = await client.post("/api/v1/auth/refresh")
    assert resp.status_code == 200
    token = resp.json()["refresh_token"]
    assert (await client.post("/api/v1/auth/logout")).status_code == 204
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": token})
    assert resp.status_code == 401


async def test_update_script_pref(client: AsyncClient) -> None:
    from tests.helpers import register

    headers = await register(client, "p@example.com")
    resp = await client.patch(
        "/api/v1/auth/me", json={"script_pref": "traditional"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["script_pref"] == "traditional"


async def test_auth_rate_limited(settings, app_state) -> None:
    from app.main import create_app
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    app = create_app(settings.model_copy(update={"rate_limit_auth": "3/60"}))
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        codes = [
            (
                await c.post("/api/v1/auth/login", json={"email": "z@example.com", "password": "x"})
            ).status_code
            for _ in range(4)
        ]
        assert codes == [401, 401, 401, 429]
        last = await c.post("/api/v1/auth/login", json={"email": "z@example.com", "password": "x"})
        assert "retry-after" in last.headers
