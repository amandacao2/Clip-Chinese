"""Embedding providers (multilingual, 1024-d by default to match bge-m3)."""

import asyncio
import hashlib
import itertools
import math
import re
from typing import Any, Protocol

import httpx

from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.providers.device import resolve_device

log = get_logger(__name__)


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _check(vectors: list[list[float]], dim: int, name: str) -> list[list[float]]:
    for v in vectors:
        if len(v) != dim:
            raise UpstreamError(f"{name} returned {len(v)}-d vectors; expected {dim}")
    return vectors


class SentenceTransformersEmbedder:
    """Local model (default BAAI/bge-m3), loaded once per process; GPU if available."""

    def __init__(self, model: str, dim: int, batch_size: int = 32, device: str = "auto") -> None:
        from sentence_transformers import SentenceTransformer

        self.name, self.dim, self.batch_size = model, dim, batch_size
        dev = resolve_device(device)
        self._model: Any = SentenceTransformer(model, device=dev)
        log.info("embedder_loaded", model=model, device=dev)

    def _encode(self, texts: list[str]) -> list[list[float]]:
        arr = self._model.encode(
            texts, batch_size=self.batch_size, normalize_embeddings=True, show_progress_bar=False
        )
        return [list(map(float, row)) for row in arr]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return _check(await asyncio.to_thread(self._encode, texts), self.dim, self.name)


class OpenAICompatibleEmbedder:
    """/v1/embeddings (OpenAI, vLLM, TEI...). Requests `dimensions` so vectors fit the column."""

    def __init__(
        self, base_url: str, api_key: str, model: str, dim: int, batch_size: int = 64
    ) -> None:
        self.name, self.dim, self.batch_size = model, dim, batch_size
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(timeout=60, headers=headers)
        self._url = base_url.rstrip("/") + "/embeddings"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            payload = {"model": self.name, "input": batch, "dimensions": self.dim}
            try:
                resp = await self._client.post(self._url, json=payload)
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise UpstreamError(f"Embedding request failed: {exc}") from exc
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            out.extend(_normalize([float(x) for x in d["embedding"]]) for d in data)
        return _check(out, self.dim, self.name)


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, dim: int, batch_size: int = 32) -> None:
        self.name, self.dim, self.batch_size = f"ollama/{model}", dim, batch_size
        self._model = model
        self._client = httpx.AsyncClient(timeout=120)
        self._url = base_url.rstrip("/") + "/api/embed"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            try:
                resp = await self._client.post(
                    self._url, json={"model": self._model, "input": texts[i : i + self.batch_size]}
                )
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise UpstreamError(f"Ollama embedding failed: {exc}") from exc
            out.extend(_normalize([float(x) for x in v]) for v in resp.json()["embeddings"])
        return _check(out, self.dim, self.name)


_TOKEN_RE = re.compile(r"[㐀-鿿]|[a-z0-9]+")


class HashingEmbedder:
    """Offline, deterministic embedder for tests/CI (CLIPZH_EMBEDDING_PROVIDER=fake).

    Signed feature hashing of CJK character unigrams/bigrams and ASCII words. It captures
    lexical overlap only, which is enough to exercise retrieval end to end without weights.
    """

    name = "hashing-ngram-v1"

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        toks = _TOKEN_RE.findall(text.lower())
        feats = toks + [a + b for a, b in itertools.pairwise(toks)]
        v = [0.0] * self.dim
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        return _normalize(v)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]
