import asyncio
import uuid
from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.state import AppState
from app.models import Explanation, Segment
from app.services import pipeline
from app.services.explain import NOT_FOUND_BODY, cited_numbers
from app.workers.context import WorkerContext
from app.workers.providers import load_providers
from httpx import AsyncClient
from sqlalchemy import func, select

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


async def clip_with_lines(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, h: dict[str, str], lines: list[str]
) -> list[dict]:
    from app.providers.asr import FakeAsr

    wctx.providers["asr"] = FakeAsr(lines)
    with (media_dir / "long.wav").open("rb") as f:
        body = (await client.post("/api/v1/clips", headers=h, files={"file": ("a.wav", f)})).json()
    cid = body["clip"]["id"]
    assert (
        await pipeline.process_clip(wctx, uuid.UUID(cid), body["job"]["id"], final_attempt=True)
        == "done"
    )
    return (await client.get(f"/api/v1/clips/{cid}/transcript", headers=h)).json()["segments"]


def test_cited_numbers() -> None:
    assert cited_numbers("uses 把 [1] and [3], not [x]") == {1, 3}


async def test_explain_grounded_with_citations_and_cache(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await clip_with_lines(client, wctx, media_dir, h, ["我把作业做完了。", "我们明天见。"])
    url = f"/api/v1/sentences/{segs[0]['id']}/explain"
    r1 = (await client.post(url, headers=h)).json()
    assert r1["grounded"] is True
    assert r1["cached"] is False
    assert r1["model"] == "fake-llm"
    assert "[1]" in r1["body"]
    assert r1["citations"][0]["n"] == 1
    assert r1["citations"][0]["slug"] == "ba-construction"
    r2 = (await client.post(url, headers=h)).json()
    assert r2["cached"] is True
    assert r2["body"] == r1["body"]
    r3 = (await client.post(url + "?refresh=true", headers=h)).json()
    assert r3["cached"] is False
    async with app_state.sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(Explanation))).scalar() == 1


async def test_concurrent_explains_share_one_cache_row(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await clip_with_lines(client, wctx, media_dir, h, ["这家店的味道真的绝了。"])
    url = f"/api/v1/sentences/{segs[0]['id']}/explain"
    results = await asyncio.gather(*(client.post(url, headers=h) for _ in range(4)))
    assert [r.status_code for r in results] == [200] * 4
    assert len({r.json()["body"] for r in results}) == 1
    async with app_state.sessionmaker() as s:
        rows = await s.execute(
            select(func.count()).select_from(Explanation).where(Explanation.model == "fake-llm")
        )
        assert rows.scalar() >= 1


async def test_explain_says_so_when_nothing_relevant(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path
) -> None:
    h = await register(client)
    segs = await clip_with_lines(client, wctx, media_dir, h, ["我们明天见。"])
    r = (await client.post(f"/api/v1/sentences/{segs[0]['id']}/explain", headers=h)).json()
    assert r["grounded"] is False
    assert r["body"] == NOT_FOUND_BODY
    assert r["citations"] == []


async def test_explain_rejects_ungrounded_llm_answers(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    class Hallucinating:
        name = "bad-llm"

        async def complete(self, *a, **k) -> str:
            return "This uses the 把 construction [7], trust me."

    h = await register(client)
    segs = await clip_with_lines(client, wctx, media_dir, h, ["我把作业做完了。"])
    app = client._transport.app  # type: ignore[attr-defined]
    app.state.resources.providers.llm = Hallucinating()
    r = (await client.post(f"/api/v1/sentences/{segs[0]['id']}/explain", headers=h)).json()
    assert r["grounded"] is False
    assert r["model"] == "bad-llm"


async def test_explain_isolation(client: AsyncClient, wctx: WorkerContext, media_dir: Path) -> None:
    a = await register(client, "a@example.com")
    b = await register(client, "b@example.com")
    segs = await clip_with_lines(client, wctx, media_dir, a, ["我把作业做完了。"])
    assert (
        await client.post(f"/api/v1/sentences/{segs[0]['id']}/explain", headers=b)
    ).status_code == 404


async def test_search_by_word_similar_and_query(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    other = await register(client, "other@example.com")
    lines = ["我把作业做完了。", "我把饭吃完了。", "今天天气很好。", "作业太多了。"]
    segs = await clip_with_lines(client, wctx, media_dir, h, lines)
    await clip_with_lines(client, wctx, media_dir, other, ["作业写完了吗？"])

    by_word = (await client.get("/api/v1/search?word=作业", headers=h)).json()
    assert by_word["mode"] == "word"
    assert {x["text"] for x in by_word["items"]} == {"我把作业做完了。", "作业太多了。"}
    page = (await client.get("/api/v1/search?word=作业&limit=1", headers=h)).json()
    assert len(page["items"]) == 1
    assert page["next_cursor"]
    page2 = (
        await client.get(
            f"/api/v1/search?word=作业&limit=1&cursor={page['next_cursor']}", headers=h
        )
    ).json()
    assert page2["items"][0]["text"] != page["items"][0]["text"]

    sim = (await client.get(f"/api/v1/search?similar_to={segs[0]['id']}", headers=h)).json()
    assert sim["mode"] == "similar"
    assert sim["items"][0]["text"] == "我把饭吃完了。"
    assert all(x["segment_id"] != segs[0]["id"] for x in sim["items"])

    q = (await client.get("/api/v1/search?q=天气", headers=h)).json()
    assert q["items"][0]["text"] == "今天天气很好。"
    assert "作业写完了吗？" not in {x["text"] for x in q["items"]}

    assert (await client.get("/api/v1/search", headers=h)).status_code == 422
    assert (await client.get("/api/v1/search?word=a&q=b", headers=h)).status_code == 422
    assert (
        await client.get(f"/api/v1/search?similar_to={uuid.uuid4()}", headers=h)
    ).status_code == 404


async def test_segment_embeddings_are_stored(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path, app_state: AppState
) -> None:
    h = await register(client)
    segs = await clip_with_lines(client, wctx, media_dir, h, ["你好。"])
    async with app_state.sessionmaker() as s:
        seg = await s.get(Segment, uuid.UUID(segs[0]["id"]))
    assert seg is not None
    assert seg.embedding is not None
    assert len(seg.embedding) == 1024


async def test_search_falls_back_to_full_text_without_embedder(
    client: AsyncClient, wctx: WorkerContext, media_dir: Path
) -> None:
    h = await register(client)
    await clip_with_lines(client, wctx, media_dir, h, ["今天天气很好。", "我们去吃火锅吧。"])
    app = client._transport.app  # type: ignore[attr-defined]
    app.state.resources.providers.embedder = None
    q = (await client.get("/api/v1/search?q=火锅", headers=h)).json()
    assert [x["text"] for x in q["items"]] == ["我们去吃火锅吧。"]
    assert (await client.get("/api/v1/search?q=，", headers=h)).json()["items"] == []
