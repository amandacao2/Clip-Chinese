"""Speech-to-text providers."""

import math
import wave
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.logging import get_logger
from app.providers.device import resolve_device

log = get_logger(__name__)


@dataclass(frozen=True)
class AsrSegment:
    start_ms: int
    end_ms: int
    text: str
    confidence: float


def segment_confidence(avg_logprob: float, no_speech_prob: float) -> float:
    """Map Whisper's per-segment scores to [0, 1]."""
    conf = math.exp(min(avg_logprob, 0.0)) * (1.0 - no_speech_prob)
    return round(min(max(conf, 0.0), 1.0), 4)


def load_pcm16k(wav: Path) -> Any:
    """Read the pipeline's 16 kHz mono PCM WAV as float32 samples in [-1, 1]."""
    import numpy as np

    with wave.open(str(wav), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise ValueError(
                f"expected 16 kHz mono 16-bit PCM, got {w.getframerate()} Hz, "
                f"{w.getnchannels()} ch, {8 * w.getsampwidth()}-bit"
            )
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


# Phrases Whisper is known to produce over silence or noise in Mandarin: they come
# from video credits in its training data, not from the audio.
HALLUCINATION_MARKERS = (
    "请不吝点赞",
    "订阅转发",
    "打赏支持",
    "明镜与点点",
    "字幕由",
    "字幕提供",
    "amara.org",
    "优优独播剧场",
    "yoyotelevision",
    # Our own initial prompt, echoed back when the audio gives Whisper nothing.
    "使用简体中文",
    "以下是普通话",
)


def is_hallucination(
    text: str, compression_ratio: float, no_speech_prob: float, avg_logprob: float
) -> bool:
    """Whisper segments to drop: loops, confident silence, and credit-roll text."""
    if compression_ratio > 2.4:
        return True
    if no_speech_prob > 0.6 and avg_logprob < -1.0:
        return True
    squashed = "".join(text.lower().split())
    return any(m in squashed for m in HALLUCINATION_MARKERS)


SENTENCE_ENDS = tuple("。！？!?")

# Nudges Whisper towards simplified characters with punctuation.
INITIAL_PROMPT = "以下是普通话的句子，使用简体中文。"


class AsrProvider(Protocol):
    name: str

    def transcribe(self, wav: Path) -> list[AsrSegment]: ...


class FasterWhisperAsr:
    """faster-whisper (CTranslate2). The model is loaded once per worker process."""

    def __init__(
        self,
        model: str = "small",
        device: str = "auto",
        compute_type: str = "auto",
        download_root: str | None = None,
    ) -> None:
        from faster_whisper import WhisperModel

        dev = resolve_device(device)
        if compute_type == "auto":
            compute_type = "float16" if dev == "cuda" else "int8"
        self.name = f"faster-whisper/{model}"
        self._model: Any = WhisperModel(
            model, device=dev, compute_type=compute_type, download_root=download_root
        )
        log.info("asr_loaded", model=model, device=dev, compute_type=compute_type)

    def transcribe(self, wav: Path) -> list[AsrSegment]:
        # Hand Whisper decoded samples: its own decoder goes through PyAV, whose
        # API changes between releases have broken it before.
        segments, _info = self._model.transcribe(
            load_pcm16k(wav),
            language="zh",
            task="transcribe",
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400},
            condition_on_previous_text=False,
            initial_prompt=INITIAL_PROMPT,
        )
        return clean_segments(
            (s.start, s.end, s.text, s.compression_ratio, s.no_speech_prob, s.avg_logprob)
            for s in segments
        )


def clean_segments(
    raw: Iterable[tuple[float, float, str, float, float, float]],
) -> list[AsrSegment]:
    """Drop hallucinations from (start, end, text, compression ratio, no-speech probability,
    average log probability) and score the rest."""
    out: list[AsrSegment] = []
    for start, end, raw_text, compression, no_speech, logprob in raw:
        text = str(raw_text).strip()
        if end <= start or not text:
            continue
        if is_hallucination(text, float(compression), float(no_speech), float(logprob)):
            continue
        conf = segment_confidence(float(logprob), float(no_speech))
        out.append(AsrSegment(int(start * 1000), int(end * 1000), text, conf))
    return out


def split_sentences(segment: dict[str, Any]) -> list[tuple[float, float, str]]:
    """Cut a segment after each sentence, at the time its last word ends: the large model
    often puts several sentences in one segment."""
    out: list[tuple[float, float, str]] = []
    text, start = "", 0.0
    words = segment.get("words") or []
    for i, word in enumerate(words):
        if not text:
            start = float(word["start"])
        text += word["word"]
        if i == len(words) - 1 or text.rstrip()[-1:] in SENTENCE_ENDS:
            out.append((start, float(word["end"]), text))
            text = ""
    return out or [(float(segment["start"]), float(segment["end"]), segment["text"])]


class MlxWhisperAsr:
    """Whisper on the graphics chip of an Apple silicon Mac. That makes the large model faster
    than the small one is on the processor."""

    def __init__(self, model: str) -> None:
        import mlx_whisper

        self.name = f"mlx/{model.rsplit('/', 1)[-1]}"
        self._model = model
        self._mlx: Any = mlx_whisper
        # MLX ties arrays to the thread that made them, so one thread does everything.
        self._thread = ThreadPoolExecutor(1, thread_name_prefix="mlx")
        # Load (and the first time, download) the model now rather than during the first clip.
        self._thread.submit(self._load).result()
        log.info("asr_loaded", model=model, device="mlx")

    def _load(self) -> None:
        import mlx.core as mx
        from mlx_whisper.transcribe import ModelHolder

        ModelHolder.get_model(self._model, mx.float16)

    def transcribe(self, wav: Path) -> list[AsrSegment]:
        return self._thread.submit(self._transcribe, wav).result()

    def _transcribe(self, wav: Path) -> list[AsrSegment]:
        result = self._mlx.transcribe(
            load_pcm16k(wav),
            path_or_hf_repo=self._model,
            language="zh",
            task="transcribe",
            condition_on_previous_text=False,
            initial_prompt=INITIAL_PROMPT,
            word_timestamps=True,
        )
        return clean_segments(
            (start, end, text, s["compression_ratio"], s["no_speech_prob"], s["avg_logprob"])
            for s in result["segments"]
            for start, end, text in split_sentences(s)
        )


DEMO_LINES = [
    "你好，今天我们去吃火锅吧。",
    "我已经饿死了，快点走吧！",
    "这家店的味道真的绝了。",
    "你要不要再来一点？",
    "不用了，我吃得太饱了。",
    "下次我请客，别跟我抢。",
]


def wav_duration_ms(wav: Path) -> int:
    with wave.open(str(wav), "rb") as w:
        return int(w.getnframes() * 1000 / max(w.getframerate(), 1))


class FakeAsr:
    """Deterministic provider for tests, CI and demos without model weights.

    Emits the demo dialogue spread evenly over the audio's duration. Never selected
    unless CLIPZH_ASR_PROVIDER=fake.
    """

    name = "fake-asr"

    def __init__(self, lines: list[str] | None = None) -> None:
        self.lines = lines or DEMO_LINES

    def transcribe(self, wav: Path) -> list[AsrSegment]:
        total = wav_duration_ms(wav)
        n = min(len(self.lines), max(1, total // 1000))
        step = total // n
        return [AsrSegment(i * step, (i + 1) * step - 50, self.lines[i], 0.9) for i in range(n)]
