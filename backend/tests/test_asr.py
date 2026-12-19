import itertools
import os
from pathlib import Path

import pytest
from app.providers.asr import DEMO_LINES, FakeAsr, segment_confidence, wav_duration_ms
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
