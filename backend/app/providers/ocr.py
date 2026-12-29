"""Burned-in subtitle OCR providers."""

import csv
import importlib.util
import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.logging import get_logger
from app.providers.device import resolve_device

log = get_logger(__name__)


# One OpenMP thread per tesseract process: frames are already processed in
# parallel by worker jobs, and under a container CPU quota tesseract's default of
# one thread per host core gets throttled into multi-second stalls.
def _tesseract_env() -> dict[str, str]:
    return {**os.environ, "OMP_THREAD_LIMIT": "1"}


@dataclass(frozen=True)
class OcrLine:
    text: str
    score: float
    # Box in frame-relative coordinates [0, 1]: x0, y0, x1, y1.
    box: tuple[float, float, float, float]


class OcrProvider(Protocol):
    name: str

    def read(self, frames: list[Path]) -> list[list[OcrLine]]: ...


class PaddleOcr:
    """PaddleOCR 3.x Chinese detector + recogniser, loaded once per process.

    Runs on ONNX Runtime on CPUs, and on PaddlePaddle (the `ocr-gpu` extra) with CUDA,
    where it uses PaddleOCR's default (medium) models.
    """

    def __init__(
        self, device: str = "auto", lang: str = "ch", model: str = "small", threads: int = 4
    ) -> None:
        from paddleocr import PaddleOCR

        gpu = resolve_device(device) == "cuda" and importlib.util.find_spec("paddle") is not None
        self.name = "paddleocr"
        options: dict[str, Any] = (
            {"lang": lang, "device": "gpu", "engine": "paddle"}
            if gpu
            else {
                "text_detection_model_name": f"PP-OCRv6_{model}_det",
                "text_recognition_model_name": f"PP-OCRv6_{model}_rec",
                "device": "cpu",
                "engine": "onnxruntime",
                "engine_config": {"intra_op_num_threads": threads},
            }
        )
        self._ocr: Any = PaddleOCR(
            **options,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        log.info("ocr_loaded", device="cuda" if gpu else "cpu", model=None if gpu else model)

    def read(self, frames: list[Path]) -> list[list[OcrLine]]:
        out: list[list[OcrLine]] = []
        for frame in frames:
            lines: list[OcrLine] = []
            for res in self._ocr.predict(str(frame)):
                data = res.json["res"] if hasattr(res, "json") else res
                h, w = _shape(data, frame)
                for text, score, box in zip(
                    data.get("rec_texts", []),
                    data.get("rec_scores", []),
                    data.get("rec_boxes", []),
                    strict=False,
                ):
                    x0, y0, x1, y1 = (float(v) for v in box)
                    lines.append(OcrLine(str(text), float(score), (x0 / w, y0 / h, x1 / w, y1 / h)))
            out.append(lines)
        return out


def _shape(data: dict[str, Any], frame: Path) -> tuple[float, float]:
    try:
        import cv2

        img = cv2.imread(str(frame))
        return float(img.shape[0]), float(img.shape[1])
    except Exception:
        boxes = data.get("rec_boxes", [])
        return (
            max((float(b[3]) for b in boxes), default=1.0),
            max((float(b[2]) for b in boxes), default=1.0),
        )


class TesseractOcr:
    """Tesseract 5 LSTM (`chi_sim`) through its CLI: a light CPU-only alternative to
    PaddleOCR for small deployments and CI. Needs `tesseract` with language data and ffmpeg.

    Burned-in subtitles are light text with a dark outline, which Tesseract reads badly over
    busy video. Each frame is upscaled, binarised (pixels brighter than `white_threshold`
    become black ink on a white page, everything else is dropped) and median-filtered to
    remove the speckle that bright background detail leaves behind.
    """

    def __init__(
        self, lang: str = "chi_sim", white_threshold: int = 200, timeout_s: float = 30
    ) -> None:
        binary, ffmpeg = shutil.which("tesseract"), shutil.which("ffmpeg")
        if binary is None or ffmpeg is None:
            raise RuntimeError("tesseract and ffmpeg must be installed")
        self.binary, self.ffmpeg = binary, ffmpeg
        self.lang = lang
        self.white_threshold = white_threshold
        self.timeout_s = timeout_s
        self.name = f"tesseract-{lang}"

    def read(self, frames: list[Path]) -> list[list[OcrLine]]:
        return [self._read_one(f) for f in frames]

    def _binarise(self, frame: Path) -> Path:
        out = frame.with_name(f"{frame.stem}.bin.png")
        th = self.white_threshold
        subprocess.run(  # noqa: S603 - fixed binary, no shell
            [
                self.ffmpeg,
                "-v",
                "error",
                "-y",
                "-i",
                str(frame),
                "-vf",
                f"scale=iw*2:-1,format=gray,lutyuv=y='if(gt(val\\,{th})\\,0\\,255)',median=radius=2",
                str(out),
            ],
            capture_output=True,
            timeout=self.timeout_s,
            check=True,
        )
        return out

    def _read_one(self, frame: Path) -> list[OcrLine]:
        try:
            image = self._binarise(frame)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            log.warning("ocr_preprocess_failed", frame=frame.name, error=str(exc))
            return []
        try:
            proc = subprocess.run(  # noqa: S603 - fixed binary, no shell
                [self.binary, str(image), "stdout", "-l", self.lang, "--psm", "6", "tsv"],
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
                env=_tesseract_env(),
            )
        except subprocess.TimeoutExpired:
            log.warning("tesseract_timeout", frame=frame.name, timeout_s=self.timeout_s)
            return []
        if proc.returncode != 0:
            log.warning("tesseract_failed", frame=frame.name, error=proc.stderr[-300:])
            return []
        return parse_tesseract_tsv(proc.stdout)


def parse_tesseract_tsv(tsv: str) -> list[OcrLine]:
    """Group word rows (level 5) into lines; Chinese words are joined without spaces."""
    rows = list(csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE))
    page_w = page_h = 1.0
    lines: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for r in rows:
        if r.get("level") == "1":
            page_w, page_h = float(r["width"]) or 1.0, float(r["height"]) or 1.0
        elif r.get("level") == "5" and (r.get("text") or "").strip() and float(r["conf"]) >= 0:
            lines.setdefault((r["block_num"], r["par_num"], r["line_num"]), []).append(r)
    out: list[OcrLine] = []
    for words in lines.values():
        text = _join_words([w["text"].strip() for w in words])
        conf = sum(float(w["conf"]) for w in words) / len(words) / 100
        x0 = min(float(w["left"]) for w in words)
        y0 = min(float(w["top"]) for w in words)
        x1 = max(float(w["left"]) + float(w["width"]) for w in words)
        y1 = max(float(w["top"]) + float(w["height"]) for w in words)
        out.append(
            OcrLine(text, round(conf, 4), (x0 / page_w, y0 / page_h, x1 / page_w, y1 / page_h))
        )
    return out


def _join_words(words: list[str]) -> str:
    """Keep a space only between two Latin/digit words (e.g. "AA 制" stays "AA制")."""
    out = ""
    for w in words:
        if out and out[-1].isascii() and out[-1].isalnum() and w[:1].isascii() and w[:1].isalnum():
            out += " "
        out += w
    return out


class AppleVisionOcr:
    """The text recognition built into macOS. It runs on the Neural Engine, so it is fast and
    needs no model download and hardly any memory."""

    name = "apple-vision"

    def __init__(self) -> None:
        import objc
        import Vision

        self._pool: Any = objc.autorelease_pool
        self._vision: Any = Vision

    def read(self, frames: list[Path]) -> list[list[OcrLine]]:
        return [self._read_one(f) for f in frames]

    def _read_one(self, frame: Path) -> list[OcrLine]:
        with self._pool():
            request = self._vision.VNRecognizeTextRequest.alloc().init()
            request.setRecognitionLevel_(self._vision.VNRequestTextRecognitionLevelAccurate)
            request.setRecognitionLanguages_(["zh-Hans", "zh-Hant", "en-US"])
            handler = self._vision.VNImageRequestHandler.alloc().initWithData_options_(
                frame.read_bytes(), None
            )
            ok, error = handler.performRequests_error_([request], None)
            if not ok:
                log.warning("ocr_failed", frame=frame.name, error=str(error))
                return []
            lines = []
            for found in request.results() or []:
                best = found.topCandidates_(1)
                if not best:
                    continue
                # Vision measures from the bottom left, OcrLine from the top left.
                box = found.boundingBox()
                x, y, w, h = box.origin.x, box.origin.y, box.size.width, box.size.height
                lines.append(
                    OcrLine(
                        str(best[0].string()),
                        float(best[0].confidence()),
                        (x, 1 - y - h, x + w, 1 - y),
                    )
                )
            return lines


class NoOcr:
    """Disables OCR (audio-only deployments)."""

    name = "none"

    def read(self, frames: list[Path]) -> list[list[OcrLine]]:
        return [[] for _ in frames]


class FakeOcr:
    """Deterministic provider for tests: returns `script[i]` for frame i (or nothing)."""

    name = "fake-ocr"

    def __init__(self, script: list[list[OcrLine]] | None = None) -> None:
        self.script = script or []

    def read(self, frames: list[Path]) -> list[list[OcrLine]]:
        return [self.script[i] if i < len(self.script) else [] for i in range(len(frames))]
