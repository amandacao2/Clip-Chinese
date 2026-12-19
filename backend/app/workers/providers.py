"""Model/provider loading for worker processes (once per process)."""

from typing import Any

from app.core.config import Settings
from app.providers.asr import AsrProvider, FakeAsr, FasterWhisperAsr
from app.providers.llm import FakeLlm, LlmProvider, OllamaLlm, OpenAICompatibleLlm
from app.providers.ocr import FakeOcr, NoOcr, OcrProvider, PaddleOcr


def build_asr(settings: Settings) -> AsrProvider:
    if settings.asr_provider == "fake":
        return FakeAsr()
    return FasterWhisperAsr(
        settings.whisper_model,
        settings.device,
        settings.whisper_compute_type,
        settings.model_cache_dir,
    )


def build_ocr(settings: Settings) -> OcrProvider:
    if settings.ocr_provider == "fake":
        return FakeOcr()
    if settings.ocr_provider == "none":
        return NoOcr()
    return PaddleOcr(settings.device)


def build_llm(settings: Settings) -> LlmProvider:
    if settings.llm_provider == "fake":
        return FakeLlm()
    if settings.llm_provider == "ollama":
        return OllamaLlm(settings.llm_base_url, settings.llm_model, settings.llm_timeout_s)
    return OpenAICompatibleLlm(
        settings.llm_base_url,
        settings.llm_api_key.get_secret_value(),
        settings.llm_model,
        settings.llm_timeout_s,
    )


def load_providers(settings: Settings) -> dict[str, Any]:
    return {
        "asr": build_asr(settings),
        "ocr": build_ocr(settings),
        "llm": build_llm(settings),
    }
