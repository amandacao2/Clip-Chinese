import uuid

import pytest
from app.core.config import Settings
from app.models import Clip, Segment, SegmentSource, User
from app.providers.embeddings import HashingEmbedder
from app.services.nlp import get_segmenter
from app.services.retrieval import Retriever, tsquery_terms
from app.services.transcript import text_hash
from sqlalchemy.ext.asyncio import AsyncSession

EMB = HashingEmbedder(1024)


async def retriever(session: AsyncSession) -> Retriever:
    return Retriever(session, EMB, await get_segmenter(Settings(env="test")))


@pytest.mark.parametrize(
    ("sentence", "slug"),
    [
        ("我把作业做完了。", "ba-construction"),
        ("我的手机被偷了。", "bei-passive"),
        ("今天比昨天冷多了。", "bi-comparison"),
        ("他一边吃饭一边看手机。", "yibian-yibian"),
        ("这家店的味道真的绝了。", "jue-le"),
        ("我饿死了，快点走吧！", "si-le-intensifier"),
        ("雨越下越大。", "yue-yue"),
        ("你不是说不来吗？", "rhetorical-bushi-ma"),
    ],
)
async def test_grammar_top1(session: AsyncSession, sentence: str, slug: str) -> None:
    hits = await (await retriever(session)).grammar(sentence, k=3)
    assert hits[0].slug == slug
    assert hits[0].content
    assert hits[0].signals


async def test_single_char_marker_needs_whole_token(session: AsyncSession) -> None:
    hits = await (await retriever(session)).grammar("虽然很贵，但是很好用。", k=5)
    slugs = [h.slug for h in hits]
    assert "suiran-danshi" in slugs
    assert "shi-equative" not in slugs


async def test_no_relevant_grammar_returns_empty(session: AsyncSession) -> None:
    assert await (await retriever(session)).grammar("我们明天见。") == []


async def test_tsquery_terms_are_valid_sql(session: AsyncSession) -> None:
    from sqlalchemy import func, select

    seg = await get_segmenter(Settings(env="test"))
    q = tsquery_terms(seg, "I'm 学生, it's 'quoted' & | !")
    assert (await session.execute(select(func.to_tsquery("simple", q)))).scalar()


async def _user_with_segments(
    session: AsyncSession, texts: list[str]
) -> tuple[User, Clip, list[Segment]]:
    user = User(email=f"{uuid.uuid4().hex}@x.com", password_hash="x")
    session.add(user)
    await session.flush()
    clip = Clip(
        user_id=user.id,
        title="c",
        original_filename="c.mp4",
        content_type="video/mp4",
        size_bytes=1,
        sha256="0" * 64,
        media_key="k",
    )
    session.add(clip)
    await session.flush()
    seg = await get_segmenter(Settings(env="test"))
    vecs = await EMB.embed(texts)
    segs = []
    for i, (t, v) in enumerate(zip(texts, vecs, strict=True)):
        s = Segment(
            clip_id=clip.id,
            user_id=user.id,
            idx=i,
            start_ms=i * 1000,
            end_ms=i * 1000 + 900,
            text=t,
            source=SegmentSource.asr,
            confidence=0.9,
            text_hash=text_hash(t),
            tokens_text=" ".join(x.word for x in seg.tokenize(t) if x.is_word),
            embedding=v,
        )
        session.add(s)
        segs.append(s)
    await session.commit()
    return user, clip, segs


async def test_similar_sentences_are_user_scoped(session: AsyncSession) -> None:
    alice, _, segs = await _user_with_segments(
        session, ["我把作业做完了。", "我把饭吃完了。", "今天天气很好。"]
    )
    bob, _, _ = await _user_with_segments(session, ["我把作业写完了。"])
    r = await retriever(session)
    hits = await r.similar_sentences(alice.id, "我把作业做完了。", k=3, exclude=segs[0].id)
    assert hits
    assert hits[0].text == "我把饭吃完了。"
    assert all(h.segment_id != segs[0].id for h in hits)
    assert "我把作业写完了。" not in [h.text for h in hits]
    bob_hits = await r.similar_sentences(bob.id, "我把作业做完了。")
    assert [h.text for h in bob_hits] == ["我把作业写完了。"]


async def test_seed_is_idempotent(session: AsyncSession) -> None:
    from app.services.grammar_kb import seed_grammar

    assert await seed_grammar(session, EMB, await get_segmenter(Settings(env="test"))) == 0
