import io
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.models import Card, Vocab
from app.providers.asr import FakeAsr
from app.services import pipeline
from app.workers.context import WorkerContext
from app.workers.providers import load_providers
from httpx import AsyncClient
from sqlalchemy import select, update

from tests.helpers import register


@pytest.fixture
def wctx(app_state: AppState, settings: Settings) -> WorkerContext:
    ctx = WorkerContext(
        settings,
        app_state.engine,
        app_state.sessionmaker,
        app_state.storage,
        load_providers(settings),
    )
    ctx.providers["asr"] = FakeAsr(["我把作业做完了。", "今天天气很好。", "我们去吃火锅吧。"])
    return ctx


async def setup_clip(client: AsyncClient, wctx: WorkerContext, media: Path, h: dict) -> list[dict]:
    with (media / "clip.mp4").open("rb") as f:
        body = (await client.post("/api/v1/clips", headers=h, files={"file": ("c.mp4", f)})).json()
    cid = body["clip"]["id"]
    assert (
        await pipeline.process_clip(wctx, uuid.UUID(cid), body["job"]["id"], final_attempt=True)
        == "done"
    )
    assert await pipeline.translate_clip(wctx, uuid.UUID(cid)) == "done"
    return (await client.get(f"/api/v1/clips/{cid}/transcript", headers=h)).json()["segments"]


async def word_states(client: AsyncClient, clip_id: str, h: dict) -> dict[str, str]:
    t = (await client.get(f"/api/v1/clips/{clip_id}/transcript", headers=h)).json()
    return {
        tok["word"]: tok["vocab_state"]
        for s in t["segments"]
        for tok in s["tokens"]
        if tok["is_word"]
    }


def tok_idx(seg: dict, word: str) -> int:
    return next(t["idx"] for t in seg["tokens"] if t["word"] == word)


async def test_create_card_with_audio_and_highlight(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await setup_clip(client, wctx, media_dir, h)
    resp = await client.post(
        "/api/v1/cards",
        headers=h,
        json={"segment_id": segs[0]["id"], "token_idx": tok_idx(segs[0], "作业")},
    )
    assert resp.status_code == 201, resp.text
    card = resp.json()
    assert card["word"] == "作业"
    assert card["pinyin"] == "zuò yè"
    assert "homework" in card["definition"]
    assert card["sentence"][card["highlight_start"] : card["highlight_end"]] == "作业"
    assert card["audio_url"] and "X-Amz-Signature" in card["audio_url"]
    assert card["clip_id"]
    async with app_state.sessionmaker() as s:
        row = await s.get(Card, uuid.UUID(card["id"]))
    assert row is not None and row.audio_key
    audio = await app_state.storage.get_bytes(row.audio_key)
    assert audio[:3] == b"ID3" or audio[:2] == b"\xff\xfb"
    # creating a card marks the word as learning
    states = await word_states(client, card["clip_id"], h)
    assert [w for w, state in states.items() if state == "learning"] == ["作业"]
    # by word works too, and duplicates conflict
    dup = await client.post(
        "/api/v1/cards", headers=h, json={"segment_id": segs[0]["id"], "word": "作业"}
    )
    assert dup.status_code == 409
    assert dup.json()["card_id"] == card["id"]


async def test_card_validation_and_isolation(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path
) -> None:
    a = await register(client, "a@example.com")
    b = await register(client, "b@example.com")
    segs = await setup_clip(client, wctx, media_dir, a)
    sid = segs[0]["id"]
    punct = next(t["idx"] for t in segs[0]["tokens"] if not t["is_word"])
    assert (
        await client.post("/api/v1/cards", headers=a, json={"segment_id": sid, "token_idx": punct})
    ).status_code == 422
    assert (
        await client.post("/api/v1/cards", headers=a, json={"segment_id": sid})
    ).status_code == 422
    assert (
        await client.post("/api/v1/cards", headers=b, json={"segment_id": sid, "word": "作业"})
    ).status_code == 404
    card = (
        await client.post("/api/v1/cards", headers=a, json={"segment_id": sid, "word": "作业"})
    ).json()
    assert (await client.delete(f"/api/v1/cards/{card['id']}", headers=b)).status_code == 404
    assert (
        await client.post(f"/api/v1/reviews/{card['id']}", headers=b, json={"rating": "good"})
    ).status_code == 404
    assert (await client.get("/api/v1/cards", headers=b)).json()["items"] == []


async def test_review_flow(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await setup_clip(client, wctx, media_dir, h)
    for w in ("作业", "天气"):
        seg = segs[0] if w == "作业" else segs[1]
        assert (
            await client.post("/api/v1/cards", headers=h, json={"segment_id": seg["id"], "word": w})
        ).status_code == 201
    due = (await client.get("/api/v1/reviews/due", headers=h)).json()
    assert due["due_count"] == 2
    assert due["total"] == 2
    first = due["cards"][0]
    assert set(first["intervals"]) == {"again", "hard", "good", "easy"}
    r = await client.post(
        f"/api/v1/reviews/{first['id']}", headers=h, json={"rating": "easy", "duration_ms": 2300}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["rating"] == 4
    assert datetime.fromisoformat(body["next_due"]) > datetime.now(UTC) + timedelta(hours=12)
    due2 = (await client.get("/api/v1/reviews/due", headers=h)).json()
    assert due2["due_count"] == 1
    assert (
        await client.post(f"/api/v1/reviews/{first['id']}", headers=h, json={"rating": "meh"})
    ).status_code == 422
    r = await client.post(
        f"/api/v1/reviews/{due2['cards'][0]['id']}", headers=h, json={"rating": 1}
    )
    assert r.json()["card"]["state"] in {1, 3}


async def test_list_cards_pagination_and_delete(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await setup_clip(client, wctx, media_dir, h)
    ids = []
    for w in ("作业", "做"):
        ids.append(
            (
                await client.post(
                    "/api/v1/cards", headers=h, json={"segment_id": segs[0]["id"], "word": w}
                )
            ).json()["id"]
        )
    p1 = (await client.get("/api/v1/cards?limit=1", headers=h)).json()
    assert len(p1["items"]) == 1
    p2 = (await client.get(f"/api/v1/cards?limit=1&cursor={p1['next_cursor']}", headers=h)).json()
    assert {p1["items"][0]["id"], p2["items"][0]["id"]} == set(ids)
    async with app_state.sessionmaker() as s:
        key = (await s.get(Card, uuid.UUID(ids[0]))).audio_key  # type: ignore[union-attr]
    assert key is not None
    assert (await client.delete(f"/api/v1/cards/{ids[0]}", headers=h)).status_code == 204
    assert not await app_state.storage.exists(key)
    # cards survive clip deletion (audio snippet is stored separately)
    await client.delete(f"/api/v1/clips/{p1['items'][0]['clip_id']}", headers=h)
    left = (await client.get("/api/v1/cards", headers=h)).json()["items"]
    assert len(left) == 1
    assert left[0]["clip_id"] is None
    assert left[0]["audio_url"]


async def test_mark_words_known_by_hand(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    await setup_clip(client, wctx, media_dir, h)
    clip_id = (await client.get("/api/v1/clips", headers=h)).json()["items"][0]["id"]

    async def known_pct() -> float:
        r = await client.get(f"/api/v1/clips/{clip_id}/analysis", headers=h)
        return r.json()["known_pct"]

    assert set((await word_states(client, clip_id, h)).values()) == {"unknown"}
    assert await known_pct() == 0
    r = await client.patch("/api/v1/vocab/天气", headers=h, json={"state": "known"})
    assert r.status_code == 200
    assert r.json() == {**r.json(), "word": "天气", "state": "known"}
    states = await word_states(client, clip_id, h)
    assert [w for w, state in states.items() if state == "known"] == ["天气"]
    assert await known_pct() > 0
    await client.patch("/api/v1/vocab/天气", headers=h, json={"state": "unknown"})
    assert await known_pct() == 0

    # Only words from the user's own clips can be stored.
    other = await register(client, "b@example.com")
    for headers, word in ((h, "蜘蛛"), (h, "。"), (other, "天气")):
        r = await client.patch(f"/api/v1/vocab/{word}", headers=headers, json={"state": "known"})
        assert r.status_code == 404
    async with app_state.sessionmaker() as s:
        assert list((await s.execute(select(Vocab.word))).scalars()) == ["天气"]


async def test_new_words_deck_and_stars(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path
) -> None:
    h = await register(client)
    wctx.providers["asr"] = FakeAsr(["我爱火锅。", "火锅和OK。"])
    await setup_clip(client, wctx, media_dir, h)

    async def deck() -> dict[str, dict]:
        items = (await client.get("/api/v1/vocab/new", headers=h)).json()
        assert len({w["word"] for w in items}) == len(items)
        return {w["word"]: w for w in items}

    async def patch(word: str, body: dict) -> dict:
        r = await client.patch(f"/api/v1/vocab/{word}", headers=h, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    words = await deck()
    assert next(iter(words)) == "火锅"  # the most frequent word comes first
    assert words["火锅"] == {
        "word": "火锅",
        "pinyin": "huǒ guō",
        "definition": "hotpot",
        "state": "unknown",
        "starred": False,
    }
    assert "。" not in words
    assert "OK" not in words

    # A star survives in the deck, and goes away with "known".
    assert (await patch("火锅", {"starred": True}))["state"] == "unknown"
    assert (await deck())["火锅"]["starred"] is True
    assert (await patch("火锅", {"state": "known"}))["starred"] is False
    assert "火锅" not in await deck()
    await patch("火锅", {"state": "unknown", "starred": True})
    assert (await deck())["火锅"]["starred"] is True
    await patch("火锅", {"starred": False})
    assert (await deck())["火锅"]["starred"] is False

    # Starring a word being learned doesn't change its state; ignored words leave the deck.
    await patch("我", {"state": "learning"})
    assert (await patch("我", {"starred": True}))["state"] == "learning"
    await patch("爱", {"state": "ignored"})
    assert "我" in await deck()
    assert "爱" not in await deck()

    assert (await client.patch("/api/v1/vocab/我", headers=h, json={})).status_code == 422
    other = await register(client, "b@example.com")
    assert (await client.get("/api/v1/vocab/new", headers=other)).json() == []


async def test_export_csv_and_anki(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await setup_clip(client, wctx, media_dir, h)
    card = (
        await client.post(
            "/api/v1/cards", headers=h, json={"segment_id": segs[2]["id"], "word": "火锅"}
        )
    ).json()
    csv_resp = await client.get("/api/v1/export/csv", headers=h)
    assert csv_resp.status_code == 200
    assert "attachment" in csv_resp.headers["content-disposition"]
    text = csv_resp.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("word,pinyin,definition")
    assert "我们去吃<b>火锅</b>吧。" in text
    assert f"clipzh-{card['id']}.mp3" in text

    apkg = await client.get("/api/v1/export/anki", headers=h)
    assert apkg.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(apkg.content))
    names = zf.namelist()
    assert "collection.anki2" in names
    assert "media" in names
    import json

    media = json.loads(zf.read("media"))
    assert f"clipzh-{card['id']}.mp3" in media.values()
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "c.anki2"
        db.write_bytes(zf.read("collection.anki2"))
        con = sqlite3.connect(db)
        flds = con.execute("select flds from notes").fetchone()[0]
        con.close()
    assert flds.startswith("火锅\x1fhuǒ guō")
    assert f"[sound:clipzh-{card['id']}.mp3]" in flds


async def test_due_respects_schedule(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await setup_clip(client, wctx, media_dir, h)
    card = (
        await client.post(
            "/api/v1/cards", headers=h, json={"segment_id": segs[0]["id"], "word": "作业"}
        )
    ).json()
    async with app_state.sessionmaker() as s:
        await s.execute(
            update(Card)
            .where(Card.id == uuid.UUID(card["id"]))
            .values(due=datetime.now(UTC) + timedelta(days=1))
        )
        await s.commit()
    due = (await client.get("/api/v1/reviews/due", headers=h)).json()
    assert due["due_count"] == 0
    assert due["total"] == 1
