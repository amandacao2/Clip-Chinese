"""Burned-in subtitle OCR providers."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.logging import get_logger
from app.providers.device import resolve_device

log = get_logger(__name__)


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
    """PaddleOCR 3.x (PP-OCRv5) Chinese detector + recogniser, loaded once per process."""

    def __init__(self, device: str = "auto", lang: str = "ch") -> None:
        from paddleocr import PaddleOCR

        dev = resolve_device(device)
        self.name = "paddleocr"
        self._ocr: Any = PaddleOCR(
            lang=lang,
            device="gpu" if dev == "cuda" else "cpu",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        log.info("ocr_loaded", device=dev)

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
