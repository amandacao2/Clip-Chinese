import itertools
import os
from pathlib import Path

import pytest
from app.providers.asr import (
    DEMO_LINES,
    FakeAsr,
    segment_confidence,
    split_sentences,
    wav_duration_ms,
)
from app.providers.device import resolve_device


def test_segment_confidence_bounds() -> None:
    assert segment_confidence(0.0, 0.0) == 1.0
    assert segment_confidence(-0.5, 0.0) == pytest.approx(0.6065, abs=1e-3)
    assert segment_confidence(-0.2, 0.5) == pytest.approx(0.4094, abs=1e-3)
    assert segment_confidence(0.3, 1.0) == 0.0


def test_resolve_device_explicit() -> None:
    assert resolve_device("cpu") == "cpu"
    assert resolve_device("cuda") == "cuda"
    assert resolve_device("auto") in {"cpu", "cuda"}


def test_fake_asr_spreads_lines_over_duration(media_dir: Path) -> None:
    wav = media_dir / "long.wav"
    total = wav_duration_ms(wav)
    segs = FakeAsr().transcribe(wav)
    assert len(segs) == len(DEMO_LINES)
    assert segs[0].start_ms == 0
    assert segs[-1].end_ms <= total
    assert all(a.end_ms <= b.start_ms for a, b in itertools.pairwise(segs))


@pytest.mark.skipif(
    not os.environ.get("CLIPZH_TEST_WHISPER_MODEL"),
    reason="set CLIPZH_TEST_WHISPER_MODEL to a faster-whisper model name or path",
)
def test_faster_whisper_real_model(media_dir: Path) -> None:
    from app.providers.asr import FasterWhisperAsr

    asr = FasterWhisperAsr(os.environ["CLIPZH_TEST_WHISPER_MODEL"], device="cpu")
    # A pure tone has no speech: VAD should drop it.
    assert asr.transcribe(media_dir / "tone.wav") == []


def test_load_pcm16k_reads_pipeline_wav(tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")
    import wave

    from app.providers.asr import load_pcm16k

    def write(path: Path, rate: int, channels: int, frames: bytes) -> Path:
        with wave.open(str(path), "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(frames)
        return path

    pcm = np.array([0, 16384, -32768, 32767], dtype="<i2").tobytes() * 4000
    samples = load_pcm16k(write(tmp_path / "ok.wav", 16000, 1, pcm))
    assert samples.dtype == np.float32
    assert len(samples) == 16000
    assert samples[:3].tolist() == [0.0, 0.5, -1.0]
    assert float(np.abs(samples).max()) <= 1.0

    with pytest.raises(ValueError, match="16 kHz mono"):
        load_pcm16k(write(tmp_path / "stereo.wav", 44100, 2, b"\0\0" * 200))


def test_is_hallucination_filters_loops_silence_and_credits() -> None:
    from app.providers.asr import is_hallucination

    assert not is_hallucination("我们明天去吃火锅吧", 1.2, 0.05, -0.3)
    assert is_hallucination("好好好好好好好好好好好好好好", 3.1, 0.05, -0.2)
    assert is_hallucination("嗯", 1.0, 0.9, -1.4)
    assert not is_hallucination("嗯", 1.0, 0.9, -0.4)
    assert is_hallucination("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目", 1.1, 0.2, -0.5)
    assert is_hallucination("字幕由 Amara.org 社区提供", 1.1, 0.2, -0.5)
    assert is_hallucination("Sui 1 使用简体中文。", 1.1, 0.2, -0.5)


def test_split_sentences_uses_word_times() -> None:
    words = [("真的", 0, 1), ("绝了。", 1, 2), ("再来", 3, 4), ("一点？", 4, 5), ("不用", 5, 6)]
    segment = {
        "start": 0,
        "end": 6,
        "text": "真的绝了。再来一点？不用",
        "words": [{"word": w, "start": a, "end": b} for w, a, b in words],
    }
    assert split_sentences(segment) == [
        (0, 2, "真的绝了。"),
        (3, 5, "再来一点？"),
        (5, 6, "不用"),
    ]
    assert split_sentences({"start": 1, "end": 2, "text": "好"}) == [(1, 2, "好")]
