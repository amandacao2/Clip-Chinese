"""Model/provider loading for worker processes (once per process)."""

from typing import Any

from app.core.config import Settings
from app.providers.asr import AsrProvider, FakeAsr, FasterWhisperAsr, MlxWhisperAsr
from app.providers.embeddings import (
    EmbeddingProvider,
    HashingEmbedder,
    OllamaEmbedder,
    OpenAICompatibleEmbedder,
    SentenceTransformersEmbedder,
)
from app.providers.llm import FakeLlm, LlmProvider, OllamaLlm, OpenAICompatibleLlm
from app.providers.ocr import (
    AppleVisionOcr,
    FakeOcr,
    NoOcr,
    OcrProvider,
    PaddleOcr,
    TesseractOcr,
)


def build_asr(settings: Settings) -> AsrProvider:
    if settings.asr_provider == "fake":
        return FakeAsr()
    if settings.asr_provider == "mlx":
        return MlxWhisperAsr(settings.mlx_whisper_model)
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
    if settings.ocr_provider == "apple":
        return AppleVisionOcr()
    if settings.ocr_provider == "tesseract":
        return TesseractOcr(settings.tesseract_lang)
    return PaddleOcr(settings.device, model=settings.paddle_ocr_model, threads=settings.ocr_threads)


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


def build_embedder(settings: Settings) -> EmbeddingProvider:
    dim = settings.embedding_dim
    if settings.embedding_provider == "fake":
        return HashingEmbedder(dim)
    if settings.embedding_provider == "openai":
        return OpenAICompatibleEmbedder(
            settings.embedding_base_url or settings.llm_base_url,
            (settings.embedding_api_key or settings.llm_api_key).get_secret_value(),
            settings.embedding_model,
            dim,
            settings.embedding_batch_size,
        )
    if settings.embedding_provider == "ollama":
        return OllamaEmbedder(
            settings.embedding_base_url or settings.llm_base_url,
            settings.embedding_model,
            dim,
            settings.embedding_batch_size,
        )
    return SentenceTransformersEmbedder(
        settings.embedding_model, dim, settings.embedding_batch_size, settings.device
    )


def load_providers(settings: Settings) -> dict[str, Any]:
    return {
        "asr": build_asr(settings),
        "ocr": build_ocr(settings),
        "llm": build_llm(settings),
        "embedder": build_embedder(settings),
    }
