import pytest
from app.providers.embeddings import HashingEmbedder
from app.services.grammar_kb import chunk_point, load_kb, marker_regex, parse_point


def test_kb_has_at_least_60_complete_points() -> None:
    points = load_kb()
    assert len(points) >= 60
    for p in points:
        assert p.title and p.pattern and p.level
        assert p.markers, f"{p.slug} has no markers"
        examples = [ln for ln in p.sections["Examples"].splitlines() if ln.startswith("- ")]
        assert len(examples) >= 2, p.slug
        assert all(" — " in ln for ln in examples), p.slug
    colloquial = [p for p in points if "colloquial" in p.tags or "internet" in p.tags]
    assert len(colloquial) >= 15


def test_parse_and_chunk() -> None:
    text = (
        "---\nslug: x\ntitle: X\nlevel: HSK 1\npattern: A 是 B\nmarkers: 是, 不是…吗\ntags: a, b\n---\n\n"
        "## Meaning\n\nm\n\n## Examples\n\n- 我是。 — I am.\n\n## Common mistakes\n\n- ✗ ✓ note\n"
    )
    p = parse_point(text)
    assert p.markers == ["是", "不是…吗"]
    chunks = chunk_point(p)
    assert [c.heading for c in chunks] == ["Meaning", "Examples", "Common mistakes"]
    assert all(c.content.startswith("X\nPattern: A 是 B") for c in chunks)
    with pytest.raises(ValueError, match="missing section"):
        parse_point(text.replace("## Examples", "## Other"))


def test_marker_regex_gap() -> None:
    assert marker_regex("越…越").search("雨越下越大")
    assert not marker_regex("越…越").search("越来")
    assert marker_regex("不是…吗").search("你不是说不来吗")


async def test_hashing_embedder_is_deterministic_and_normalized() -> None:
    e = HashingEmbedder(1024)
    a, b, c = await e.embed(["我把作业做完了", "我把作业做完了", "今天天气很好"])
    assert a == b
    assert abs(sum(x * x for x in a) - 1.0) < 1e-6
    sim_same = sum(x * y for x, y in zip(a, b, strict=True))
    sim_diff = sum(x * y for x, y in zip(a, c, strict=True))
    assert sim_same > sim_diff
