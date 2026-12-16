from app.core.config import Settings
from app.main import create_app
from httpx import AsyncClient


async def test_healthz(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_readyz_checks_dependencies(client: AsyncClient) -> None:
    resp = await client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["checks"] == {"database": "ok", "redis": "ok"}


async def test_readyz_degraded_when_db_unreachable() -> None:
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    bad = Settings(
        env="test",
        database_url="postgresql+asyncpg://x:y@127.0.0.1:1/none",
        redis_url="redis://127.0.0.1:1/0",
        log_json=False,
    )
    app = create_app(bad)
    async with LifespanManager(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            resp = await c.get("/readyz")
    assert resp.status_code == 503
    assert resp.json()["status"] == "degraded"


async def test_metrics_exposed(client: AsyncClient) -> None:
    await client.get("/healthz")
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert "clipzh_http_request_duration_seconds" in resp.text


async def test_request_id_echoed_and_generated(client: AsyncClient) -> None:
    resp = await client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"
    resp = await client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})
    assert resp.headers["x-request-id"] != "bad id with spaces"
    assert len(resp.headers["x-request-id"]) == 32


async def test_unknown_route_is_problem_json(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/nope", headers={"X-Request-ID": "rid-1"})
    assert resp.status_code == 404
    assert resp.headers["content-type"] == "application/problem+json"
    body = resp.json()
    assert body["status"] == 404
    assert body["title"] == "Not Found"
    assert body["request_id"] == "rid-1"
    assert body["instance"] == "/api/v1/nope"


async def test_openapi_served(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/openapi.json")
    assert resp.status_code == 200
    assert resp.json()["info"]["title"] == "Clip to Chinese API"
