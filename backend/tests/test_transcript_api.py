import uuid
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.models import Clip, Segment, Vocab, VocabState
from app.services import pipeline
from app.workers.context import WorkerContext
from app.workers.providers import load_providers
from httpx import AsyncClient
from sqlalchemy import select

from tests.helpers import register


@pytest.fixture
def wctx(app_state: AppState, settings: Settings) -> WorkerContext:
    return WorkerContext(
        settings,
        app_state.engine,
        app_state.sessionmaker,
        app_state.storage,
        load_providers(settings),
    )


async def processed_clip(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, headers: dict[str, str]
) -> str:
    with (media_dir / "long.wav").open("rb") as f:
        resp = await client.post("/api/v1/clips", headers=headers, files={"file": ("a.wav", f)})
    body = resp.json()
    clip_id = body["clip"]["id"]
    result = await pipeline.process_clip(
        wctx, uuid.UUID(clip_id), body["job"]["id"], final_attempt=True
    )
    assert result == "done"
    return clip_id


async def test_transcript_has_tokens_pinyin_definitions(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path
) -> None:
    h = await register(client)
    clip_id = await processed_clip(client, wctx, media_dir, h)
    resp = await client.get(f"/api/v1/clips/{clip_id}/transcript", headers=h)
    assert resp.status_code == 200
    t = resp.json()
    assert t["script"] == "simplified"
    first = t["segments"][0]
    assert first["text"] == "你好，今天我们去吃火锅吧。"
    assert first["translation"] == "[EN] 你好，今天我们去吃火锅吧。"
    assert first["analyzed"] is True
    by_word = {tok["word"]: tok for tok in first["tokens"]}
    assert by_word["火锅"]["pinyin"] == "huǒ guō"
    assert "hotpot" in by_word["火锅"]["definition"].lower()
    assert by_word["今天"]["hsk_level"] == 1
    assert by_word["，"]["is_word"] is False
    # Offsets reconstruct the sentence
    text = first["text"]
    assert all(text[tok["char_start"] :].startswith(tok["word"]) for tok in first["tokens"])
    # Traditional display
    trad = (
        await client.get(f"/api/v1/clips/{clip_id}/transcript?script=traditional", headers=h)
    ).json()
    assert trad["segments"][1]["display_text"].startswith("我已經餓死了")
    assert trad["segments"][1]["text"].startswith("我已经饿死了")


async def test_analysis_stats_follow_vocab_states(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    clip_id = await processed_clip(client, wctx, media_dir, h)
    a = (await client.get(f"/api/v1/clips/{clip_id}/analysis", headers=h)).json()
    assert a["total_words"] > 10
    assert a["known_pct"] == 0.0
    assert sum(a["hsk_distribution"].values()) == a["unique_words"]
    top = [w["word"] for w in a["top_unknown"]]
    assert top
    assert all(w["score"] > 0 for w in a["top_unknown"])
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    async with app_state.sessionmaker() as s:
        s.add(Vocab(user_id=uuid.UUID(me["id"]), word="我", state=VocabState.known))
        ignored = next(w for w in top if w != "我")
        s.add(Vocab(user_id=uuid.UUID(me["id"]), word=ignored, state=VocabState.ignored))
        await s.commit()
    b = (await client.get(f"/api/v1/clips/{clip_id}/analysis", headers=h)).json()
    assert b["known_pct"] > 0
    assert ignored not in [w["word"] for w in b["top_unknown"]]


async def test_segment_edit_reanalyzes_only_that_segment(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    clip_id = await processed_clip(client, wctx, media_dir, h)
    async with app_state.sessionmaker() as s:
        segs = list(
            (
                await s.execute(
                    select(Segment).where(Segment.clip_id == clip_id).order_by(Segment.idx)
                )
            ).scalars()
        )
    target, other = segs[0], segs[1]
    before_other = other.analyzed_at
    resp = await client.patch(
        f"/api/v1/segments/{target.id}", headers=h, json={"text": "我們去銀行吧"}
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["text"] == "我们去银行吧"  # normalised to Simplified
    assert body["source"] == "user"
    pending = (await client.get(f"/api/v1/clips/{clip_id}/transcript", headers=h)).json()
    assert pending["segments"][0]["analyzed"] is False
    assert pending["segments"][0]["tokens"] == []
    assert await pipeline.reanalyze_segment(wctx, target.id) == "done"
    after = (await client.get(f"/api/v1/clips/{clip_id}/transcript", headers=h)).json()
    seg0 = after["segments"][0]
    assert seg0["analyzed"] is True
    assert {t["word"]: t["pinyin"] for t in seg0["tokens"]}["银行"] == "yín háng"
    async with app_state.sessionmaker() as s:
        o = await s.get(Segment, other.id)
    assert o is not None and o.analyzed_at == before_other


async def test_segment_edit_isolation_and_validation(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    a = await register(client, "a@example.com")
    b = await register(client, "b@example.com")
    clip_id = await processed_clip(client, wctx, media_dir, a)
    async with app_state.sessionmaker() as s:
        seg = (await s.execute(select(Segment).where(Segment.clip_id == clip_id))).scalars().first()
    assert seg is not None
    assert (
        await client.patch(f"/api/v1/segments/{seg.id}", headers=b, json={"text": "x"})
    ).status_code == 404
    assert (
        await client.patch(f"/api/v1/segments/{seg.id}", headers=a, json={"text": ""})
    ).status_code == 422
    assert (await client.get(f"/api/v1/clips/{clip_id}/transcript", headers=b)).status_code == 404
    assert (await client.get(f"/api/v1/clips/{clip_id}/analysis", headers=b)).status_code == 404
    assert isinstance(Clip, type)


async def test_dictionary_lookup(client: AsyncClient) -> None:
    h = await register(client)
    resp = await client.get("/api/v1/dictionary/銀行", headers=h)
    assert resp.status_code == 200
    d = resp.json()
    assert d["word"] == "银行"
    assert d["vocab_state"] == "unknown"
    assert any(e["pinyin"] == "yín háng" for e in d["entries"])
