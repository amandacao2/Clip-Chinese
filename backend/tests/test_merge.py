import pytest
from app.models import SegmentSource
from app.providers.asr import AsrSegment
from app.providers.ocr import OcrLine
from app.services.merge import combine, merge
from app.services.ocr_track import OcrSegment, frame_text, is_subtitle_line, track
from app.services.textnorm import cer, normalize, similarity, to_traditional

SUB_BOX = (0.3, 0.6, 0.7, 0.75)


def line(text: str, score: float = 0.95, box=SUB_BOX) -> OcrLine:
    return OcrLine(text, score, box)


def test_normalize_traditional_and_fullwidth() -> None:
    assert normalize("這家店真的絕了!") == "这家店真的绝了！"
    assert normalize("  ＡＢＣ  你好  ") == "ABC 你好"
    assert to_traditional("这家店") == "這家店"


def test_similarity_and_cer() -> None:
    assert similarity("你好，世界", "你好世界") == 1.0
    assert similarity("今天天气很好", "今天天汽很好") == pytest.approx(5 / 6, abs=0.01)
    assert cer("今天天气很好。", "今天天汽很好") == pytest.approx(1 / 6)
    assert cer("", "") == 0.0


def test_subtitle_line_filter() -> None:
    assert is_subtitle_line(line("我们走吧"))
    assert not is_subtitle_line(line("我们走吧", score=0.3))
    assert not is_subtitle_line(line("@douyin_user123"))
    assert not is_subtitle_line(line("我们走吧", box=(0.0, 0.6, 0.15, 0.7)))  # corner logo


def test_frame_text_joins_lines_top_to_bottom() -> None:
    lines = [line("第二行", box=(0.3, 0.8, 0.7, 0.9)), line("第一行", box=(0.3, 0.6, 0.7, 0.7))]
    assert frame_text(lines)[0] == "第一行第二行"


def test_track_dedupes_flicker_and_drops_watermarks() -> None:
    wm = line("抖音号小明", 0.99, (0.3, 0.9, 0.7, 0.97))
    frames = [
        [line("今天我们去吃火锅"), wm],
        [line("今天我们去吃火锅"), wm],
        [line("今天我们去吃火锅", 0.8), wm],  # same caption, lower score
        [line("今天我们去吃火锅"), wm],
        [wm],
        [line("我已经饿死了"), wm],
        [line("我已经饿死了"), wm],
        [line("杂"), wm],  # too short, filtered
        [wm],
        [wm],
    ]
    segs = track(frames, fps=2.0, duration_ms=5000)
    assert [s.text for s in segs] == ["今天我们去吃火锅", "我已经饿死了"]
    assert segs[0].start_ms == 0
    assert segs[0].end_ms == 2000
    assert segs[1].start_ms == 2500


def test_track_drops_watermark_only_run() -> None:
    wm = line("小明的日常", 0.99, (0.3, 0.9, 0.7, 0.97))
    frames = [[wm] for _ in range(10)]
    assert track(frames, fps=2.0, duration_ms=5000) == []


def test_track_drops_single_frame_noise() -> None:
    assert track([[line("噪音文字", 0.7)]], fps=2.0, duration_ms=1000) == []


def test_combine_prefers_confident_source_per_character() -> None:
    # ASR heard a homophone (汽 for 气); OCR is more confident.
    assert combine("今天天汽很好", "今天天气很好", 0.6, 0.95) == "今天天气很好"
    # OCR misread a character; ASR more confident.
    assert combine("今天天气很好", "今大天气很好", 0.95, 0.6) == "今天天气很好"


def test_merge_agreeing_sources_takes_ocr_wording_with_asr_punctuation() -> None:
    asr = [AsrSegment(0, 2000, "这家店的味道真的绝了。", 0.8)]
    ocr = [OcrSegment(100, 1900, "这家店的味道真的绝了", 0.97, 4)]
    [d] = merge(asr, ocr)
    assert d.text == "这家店的味道真的绝了。"
    assert d.source == SegmentSource.merged
    assert d.ocr_text == "这家店的味道真的绝了"


def test_merge_partial_agreement_combines() -> None:
    asr = [AsrSegment(0, 2000, "我已经饿死了快点走吧", 0.55)]
    ocr = [OcrSegment(0, 2000, "我已经饿死了，快点走吧！", 0.96, 5)]
    [d] = merge(asr, ocr)
    assert d.source == SegmentSource.merged
    assert "饿死了" in d.text


def test_merge_disagreement_picks_more_confident() -> None:
    asr = [AsrSegment(0, 2000, "完全不同的句子", 0.9)]
    ocr = [OcrSegment(0, 2000, "广告文字出现在这里", 0.7, 3)]
    [d] = merge(asr, ocr)
    assert d.source == SegmentSource.asr
    assert d.text == "完全不同的句子"


def test_merge_keeps_confident_ocr_only_segments_and_sorts() -> None:
    asr = [AsrSegment(3000, 4000, "第二句。", 0.8)]
    ocr = [
        OcrSegment(0, 1500, "片头标题文字", 0.97, 3),
        OcrSegment(5000, 6000, "低置信度", 0.5, 2),
    ]
    drafts = merge(asr, ocr)
    assert [d.text for d in drafts] == ["片头标题文字", "第二句。"]
    assert drafts[0].source == SegmentSource.ocr


def test_merge_without_ocr_normalizes_asr() -> None:
    [d] = merge([AsrSegment(0, 1000, "這是繁體字", 0.7)], [])
    assert d.text == "这是繁体字"
    assert d.source == SegmentSource.asr


def test_track_rejoins_caption_split_by_a_misread_frame() -> None:
    good = [line("老师讲得非常清楚", 0.9)]
    bad = [line("老师进得非浊请区", 0.61)]
    nxt = [line("只要你努力就一定能成功", 0.95)]
    frames = [good, good, bad, good, good, good, [], nxt, nxt]
    segs = track(frames, fps=2.5, duration_ms=10_000, watermark_fraction=1.1)
    assert [s.text for s in segs] == ["老师讲得非常清楚", "只要你努力就一定能成功"]
    assert segs[0].frames == 5
    assert segs[0].start_ms == 0
    assert segs[0].end_ms == 2400


def test_merge_agreeing_but_shaky_ocr_does_not_overrule_confident_asr() -> None:
    asr = [AsrSegment(0, 2000, "这家店的味道真的绝了", 0.92)]
    ocr = [OcrSegment(0, 2000, "这家店的味道吉的绝了", 0.7, 5)]
    (d,) = merge(asr, ocr)
    assert d.text == "这家店的味道真的绝了"
    assert d.source == SegmentSource.merged
