import shutil
from pathlib import Path

import pytest
from app.providers.ocr import TesseractOcr, parse_tesseract_tsv
from app.services.media import extract_frames, probe
from app.services.ocr_track import track
from evals.metrics import cer, cer_counts, hit_at_k, normalize, reciprocal_rank
from evals.run import check, to_markdown

TSV_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def test_normalize_ignores_script_punctuation_and_case() -> None:
    assert normalize("我們去吃火鍋吧！ OK") == "我们去吃火锅吧ok"


def test_cer() -> None:
    assert cer("今天我们去吃火锅", "今天我们去吃火锅") == 0
    assert cer_counts("今天我们去吃火锅", "今天我门去吃火锅吧") == (2, 8)
    assert cer("", "") == 0
    assert cer("", "多余") == 1.0


def test_retrieval_metrics() -> None:
    assert hit_at_k(["ba"], ["bei", "ba"], 1) is False
    assert hit_at_k(["ba"], ["bei", "ba"], 3) is True
    assert reciprocal_rank(["ba"], ["bei", "ba"]) == 0.5
    assert reciprocal_rank(["ba"], []) == 0.0


def test_check_and_markdown() -> None:
    report = {
        "config": {"asr": "faster_whisper", "ocr": "tesseract"},
        "transcription": {"asr_cer": 0.3, "ocr_cer": 0.08, "merged_cer": 0.05},
        "retrieval": {"hit_at_1": 0.8, "hit_at_3": 0.95, "queries": 30, "embedder": "x"},
    }
    failures = check(report, {"asr_cer": 0.4, "ocr_cer": 0.05, "hit_at_3": 0.9, "mrr": 0.8})
    assert failures == ["ocr_cer=0.08 (threshold max 0.05)"]
    md = to_markdown(report)
    assert "| OCR CER (tesseract) | 8.0% |" in md
    assert "| Grammar retrieval hit@3 | 0.95 |" in md


def test_parse_tesseract_tsv_groups_words_into_lines() -> None:
    rows = [
        TSV_HEADER,
        "1\t1\t0\t0\t0\t0\t0\t0\t1000\t400\t-1\t",
        "5\t1\t1\t1\t1\t1\t200\t300\t60\t50\t90\t我们",
        "5\t1\t1\t1\t1\t2\t260\t300\t60\t50\t80\t吃饭",
        "5\t1\t1\t1\t1\t3\t320\t300\t40\t50\t70\tAA",
        "5\t1\t1\t1\t1\t4\t360\t300\t40\t50\t70\tOK",
        "5\t1\t1\t1\t2\t1\t800\t360\t100\t30\t-1\t ",
    ]
    (line,) = parse_tesseract_tsv("\n".join(rows))
    assert line.text == "我们吃饭AA OK"
    assert line.score == pytest.approx(0.775)
    assert line.box == pytest.approx((0.2, 0.75, 0.4, 0.875))


needs_tools = pytest.mark.skipif(
    not all(shutil.which(b) for b in ("espeak-ng", "tesseract", "ffmpeg")),
    reason="espeak-ng, tesseract and ffmpeg are needed to render and read a clip",
)


@needs_tools
async def test_rendered_clip_round_trips_through_tesseract(tmp_path: Path) -> None:
    from evals.synth import render_clip

    lines = ["今天我们去吃火锅吧", "这家店的味道真的绝了"]
    clip = render_clip("rt", lines, tmp_path)
    info = await probe(clip.path)
    assert info.has_video and info.has_audio
    frames = await extract_frames(clip.path, tmp_path / "frames", 2.5, 0.4)
    segments = track(TesseractOcr().read(frames), 2.5, int(info.duration_s * 1000))
    assert cer("".join(lines), "".join(s.text for s in segments)) <= 0.1
    # Captions are timed to the speech they belong to; the watermark is gone.
    assert len(segments) == 2
    assert segments[0].end_ms <= clip.cues[1].start_ms + 800
    assert all("clipzh" not in s.text for s in segments)


@needs_tools
def test_tesseract_frame_timeout_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = tmp_path / "slow-tesseract"
    slow.write_text("#!/bin/sh\nsleep 5\n")
    slow.chmod(0o755)
    frame = tmp_path / "f_000001.png"
    frame.write_bytes(b"")
    ocr = TesseractOcr(timeout_s=0.3)
    ocr.binary = str(slow)
    monkeypatch.setattr(ocr, "_binarise", lambda f: f)
    assert ocr.read([frame]) == [[]]
