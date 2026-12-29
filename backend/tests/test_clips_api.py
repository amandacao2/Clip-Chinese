import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from app.core.config import Settings
from app.core.state import AppState
from app.main import create_app
from app.services.clips import remove_stale_uploads
from app.workers.queue import queue_depth
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from tests.helpers import register


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    path: Path,
    title: str | None = None,
    emoji: str | None = None,
):
    data = {k: v for k, v in {"title": title, "emoji": emoji}.items() if v}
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


@asynccontextmanager
async def _client_with(settings: Settings, **limits: float) -> AsyncIterator[AsyncClient]:
    app = create_app(settings.model_copy(update=limits))
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        yield c


async def test_upload_limits(settings: Settings, app_state: AppState, media_dir: Path) -> None:
    # The hard limits are twice those of one clip: up to there an upload is split.
    async with _client_with(settings, max_upload_bytes=20_000) as c:
        h = await register(c)
        too_big = await _upload(c, h, media_dir / "long.wav")
        assert too_big.status_code == 413
    async with _client_with(settings, max_duration_s=3) as c:
        h = await register(c, "long@example.com")
        too_long = await _upload(c, h, media_dir / "long.wav")
        assert too_long.status_code == 422
        assert "limited to" in too_long.json()["detail"]
    assert await queue_depth(app_state.redis) == 0


async def test_big_upload_becomes_two_clips(
    settings: Settings, app_state: AppState, media_dir: Path
) -> None:
    size = (media_dir / "long.wav").stat().st_size
    async with _client_with(settings, max_upload_bytes=size - 1) as c:
        h = await register(c)
        resp = await _upload(c, h, media_dir / "long.wav", "Dinner", "🍜")
        assert resp.status_code == 202, resp.text
        body = resp.json()
        assert [x["title"] for x in body["clips"]] == [
            "Dinner (part 1 of 2)",
            "Dinner (part 2 of 2)",
        ]
        assert body["clip"] == body["clips"][0]
        assert all(3900 < x["duration_ms"] < 4100 for x in body["clips"])
        assert all(x["emoji"] == "🍜" and x["size_bytes"] < size for x in body["clips"])
        # Each half is its own clip with its own job, and part 1 is listed first.
        assert await queue_depth(app_state.redis) == 2
        listed = (await c.get("/api/v1/clips", headers=h)).json()["items"]
        assert [x["id"] for x in listed] == [x["id"] for x in body["clips"]]
        me = (await c.get("/api/v1/auth/me", headers=h)).json()
        for x in body["clips"]:
            assert await app_state.storage.exists(f"users/{me['id']}/clips/{x['id']}/source.wav")
    assert not list(Path(settings.tmp_dir).glob("upload-*"))


async def test_long_upload_becomes_two_clips(
    settings: Settings, app_state: AppState, media_dir: Path
) -> None:
    async with _client_with(settings, max_duration_s=2) as c:
        h = await register(c)
        resp = await _upload(c, h, media_dir / "clip.mp4", "x" * 255)
        assert resp.status_code == 202, resp.text
        titles = [x["title"] for x in resp.json()["clips"]]
        assert [len(t) for t in titles] == [255, 255]
        assert titles[1].endswith("x (part 2 of 2)")


async def test_emoji_is_saved_and_checked(client: AsyncClient, media_dir: Path) -> None:
    h = await register(client)
    for emoji in ["🍜", "👨‍👩‍👧", "🇨🇳", "❤️", "1️⃣"]:
        resp = await _upload(client, h, media_dir / "tone.mp3", emoji=emoji)
        assert resp.status_code == 202, resp.text
        assert resp.json()["clip"]["emoji"] == emoji
    assert (await _upload(client, h, media_dir / "tone.mp3")).json()["clip"]["emoji"] is None
    for bad in ["abc", "7", "🍜 x"]:
        assert (await _upload(client, h, media_dir / "tone.mp3", emoji=bad)).status_code == 422


def test_stale_upload_folders_are_removed(tmp_path: Path) -> None:
    for name in ["upload-old", "upload-new", "other"]:
        (tmp_path / name).mkdir()
    for name in ["upload-old", "other"]:
        os.utime(tmp_path / name, (0, 0))
    remove_stale_uploads(str(tmp_path))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["other", "upload-new"]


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
