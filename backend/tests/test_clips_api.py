from pathlib import Path

from app.core.state import AppState
from app.workers.queue import queue_depth
from httpx import AsyncClient

from tests.helpers import register


async def _upload(
    client: AsyncClient, headers: dict[str, str], path: Path, title: str | None = None
):
    data = {"title": title} if title else {}
    with path.open("rb") as f:
        return await client.post(
            "/api/v1/clips", headers=headers, files={"file": (path.name, f)}, data=data
        )


async def test_upload_accepted_and_enqueued(
    client: AsyncClient, app_state: AppState, media_dir: Path
) -> None:
    h = await register(client)
    resp = await _upload(client, h, media_dir / "clip.mp4", "Dinner chat")
    assert resp.status_code == 202, resp.text
    body = resp.json()
    clip = body["clip"]
    assert resp.headers["location"] == f"/api/v1/clips/{clip['id']}"
    assert clip["status"] == "queued" and clip["stage"] == "queued"
    assert clip["title"] == "Dinner chat"
    assert clip["has_video"] is True
    assert 2500 < clip["duration_ms"] < 3500
    assert body["job"]["id"] == f"clip:{clip['id']}:1"
    assert await queue_depth(app_state.redis) == 1
    detail = (await client.get(f"/api/v1/clips/{clip['id']}", headers=h)).json()
    assert "X-Amz-Signature" in detail["media_url"]


async def test_upload_rejects_non_media(
    client: AsyncClient, media_dir: Path, tmp_path: Path
) -> None:
    h = await register(client)
    fake = tmp_path / "video.mp4"
    fake.write_bytes((media_dir / "notes.txt").read_bytes())
    resp = await _upload(client, h, fake)
    assert resp.status_code == 415
    assert resp.headers["content-type"] == "application/problem+json"


async def test_upload_rejects_no_audio(client: AsyncClient, media_dir: Path) -> None:
    h = await register(client)
    resp = await _upload(client, h, media_dir / "silent.mp4")
    assert resp.status_code == 422
    assert "no audio" in resp.json()["detail"]


async def test_upload_limits(settings, app_state, media_dir: Path) -> None:
    from app.main import create_app
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    app = create_app(settings.model_copy(update={"max_upload_bytes": 20_000, "max_duration_s": 5}))
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        h = await register(c)
        too_big = await _upload(c, h, media_dir / "clip.mp4")
        assert too_big.status_code == 413
        too_long = await _upload(c, h, media_dir / "long.wav")
        # long.wav is 8 s and ~256 KB: whichever limit trips first, it must be rejected.
        assert too_long.status_code in {413, 422}
    app = create_app(settings.model_copy(update={"max_duration_s": 5}))
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        h = await register(c, "long@example.com")
        resp = await _upload(c, h, media_dir / "long.wav")
        assert resp.status_code == 422
        assert "limited to" in resp.json()["detail"]


async def test_list_pagination_and_isolation(client: AsyncClient, media_dir: Path) -> None:
    a = await register(client, "a@example.com")
    b = await register(client, "b@example.com")
    ids = []
    for i in range(3):
        ids.append((await _upload(client, a, media_dir / "tone.mp3", f"c{i}")).json()["clip"]["id"])
    page1 = (await client.get("/api/v1/clips?limit=2", headers=a)).json()
    assert [c["title"] for c in page1["items"]] == ["c2", "c1"]
    assert page1["next_cursor"]
    page2 = (
        await client.get(f"/api/v1/clips?limit=2&cursor={page1['next_cursor']}", headers=a)
    ).json()
    assert [c["title"] for c in page2["items"]] == ["c0"]
    assert page2["next_cursor"] is None
    # User B sees nothing and cannot read or delete A's clip.
    assert (await client.get("/api/v1/clips", headers=b)).json()["items"] == []
    assert (await client.get(f"/api/v1/clips/{ids[0]}", headers=b)).status_code == 404
    assert (await client.delete(f"/api/v1/clips/{ids[0]}", headers=b)).status_code == 404
    bad = await client.get("/api/v1/clips?cursor=!!notacursor", headers=a)
    assert bad.status_code == 422


async def test_delete_removes_media(
    client: AsyncClient, app_state: AppState, media_dir: Path
) -> None:
    h = await register(client)
    clip = (await _upload(client, h, media_dir / "tone.wav")).json()["clip"]
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    key = f"users/{me['id']}/clips/{clip['id']}/source.wav"
    assert await app_state.storage.exists(key)
    assert (await client.delete(f"/api/v1/clips/{clip['id']}", headers=h)).status_code == 204
    assert not await app_state.storage.exists(key)
    assert (await client.get(f"/api/v1/clips/{clip['id']}", headers=h)).status_code == 404


async def test_retry_only_failed(client: AsyncClient, app_state: AppState, media_dir: Path) -> None:
    from app.models import Clip, ClipStatus
    from sqlalchemy import update

    h = await register(client)
    clip = (await _upload(client, h, media_dir / "tone.wav")).json()["clip"]
    resp = await client.post(f"/api/v1/clips/{clip['id']}/retry", headers=h)
    assert resp.status_code == 409
    async with app_state.sessionmaker() as s:
        await s.execute(
            update(Clip).where(Clip.id == clip["id"]).values(status=ClipStatus.failed, error="x")
        )
        await s.commit()
    resp = await client.post(f"/api/v1/clips/{clip['id']}/retry", headers=h)
    assert resp.status_code == 202
    assert resp.json()["job"]["id"].endswith(":2")
    assert resp.json()["clip"]["attempts"] == 2
    assert resp.json()["clip"]["error"] is None


async def test_queue_depth_endpoint(client: AsyncClient, media_dir: Path) -> None:
    h = await register(client)
    await _upload(client, h, media_dir / "tone.wav")
    assert (await client.get("/api/v1/internal/queue")).json() == {"depth": 1}


async def test_upload_requires_auth(client: AsyncClient, media_dir: Path) -> None:
    resp = await _upload(client, {}, media_dir / "tone.wav")
    assert resp.status_code == 401
