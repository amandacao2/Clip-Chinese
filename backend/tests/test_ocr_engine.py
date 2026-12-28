"""PaddleOCR must not need PaddlePaddle on CPUs: it has no Linux arm64 wheels."""

import sys
from types import SimpleNamespace

import pytest
from app.providers import ocr


@pytest.mark.parametrize(
    ("resolved", "paddle_installed", "device", "engine"),
    [
        ("cpu", False, "cpu", "onnxruntime"),
        ("cpu", True, "cpu", "onnxruntime"),
        ("cuda", False, "cpu", "onnxruntime"),
        ("cuda", True, "gpu", "paddle"),
    ],
)
def test_paddleocr_engine(monkeypatch, resolved, paddle_installed, device, engine) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setitem(
        sys.modules, "paddleocr", SimpleNamespace(PaddleOCR=lambda **kw: seen.update(kw))
    )
    monkeypatch.setattr(ocr, "resolve_device", lambda _: resolved)
    monkeypatch.setattr(
        ocr.importlib.util, "find_spec", lambda _: object() if paddle_installed else None
    )
    ocr.PaddleOcr("auto")
    assert (seen["device"], seen["engine"]) == (device, engine)
    if device == "cpu":
        assert seen["text_detection_model_name"] == "PP-OCRv6_small_det"
        assert seen["engine_config"] == {"intra_op_num_threads": 4}
