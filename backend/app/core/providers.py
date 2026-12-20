"""Providers used by the API process (LLM over HTTP, optional query embedder).

Heavy local models belong to workers. A local sentence-transformers embedder is only loaded
in the api when CLIPZH_API_LOCAL_EMBEDDER=true; otherwise (or if the `ml` extra is missing)
the api uses stored segment embeddings and full-text search.
"""

from dataclasses import dataclass

from app.core.config import Settings
from app.core.logging import get_logger
from app.providers.embeddings import EmbeddingProvider
from app.providers.llm import LlmProvider

log = get_logger(__name__)


@dataclass
class ApiProviders:
    llm: LlmProvider
    embedder: EmbeddingProvider | None


def build_api_providers(settings: Settings) -> ApiProviders:
    from app.workers.providers import build_embedder, build_llm

    embedder: EmbeddingProvider | None = None
    if settings.embedding_provider == "sentence_transformers" and not settings.api_local_embedder:
        # Don't load model weights into every api replica; stored vectors cover explain and
        # "similar to" search, and free-text search falls back to full-text.
        return ApiProviders(build_llm(settings), None)
    try:
        embedder = build_embedder(settings)
    except ImportError as exc:
        log.warning("api_embedder_unavailable", reason=str(exc))
        embedder = None
    return ApiProviders(build_llm(settings), embedder)
