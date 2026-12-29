"""LLM providers: OpenAI-compatible hosted APIs and local Ollama, chosen by config."""

import asyncio
import json
import re
from typing import Protocol

import httpx

from app.core.errors import UpstreamError
from app.core.logging import get_logger

log = get_logger(__name__)
RETRYABLE = {408, 409, 425, 429, 500, 502, 503, 504}


class LlmProvider(Protocol):
    name: str

    async def complete(
        self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 800
    ) -> str: ...


async def _post_with_retries(
    client: httpx.AsyncClient, url: str, payload: dict[str, object], tries: int = 3
) -> dict[str, object]:
    delay = 1.0
    for attempt in range(1, tries + 1):
        try:
            resp = await client.post(url, json=payload)
            if resp.status_code in RETRYABLE and attempt < tries:
                raise httpx.HTTPStatusError("retryable", request=resp.request, response=resp)
            resp.raise_for_status()
            data: dict[str, object] = resp.json()
            return data
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            if attempt >= tries or (status is not None and status not in RETRYABLE):
                raise UpstreamError(f"LLM request failed: {status or type(exc).__name__}") from exc
            log.warning("llm_retry", attempt=attempt, status=status)
            await asyncio.sleep(delay)
            delay *= 2
    raise UpstreamError("LLM request failed")  # pragma: no cover


class OpenAICompatibleLlm:
    """Any /v1/chat/completions endpoint (OpenAI, Together, vLLM, LM Studio, ...)."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout_s: float = 60) -> None:
        self.name = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(timeout=timeout_s, headers=headers)
        self._model = model

    async def complete(
        self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 800
    ) -> str:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = await _post_with_retries(self._client, self._url, payload)
        try:
            return str(data["choices"][0]["message"]["content"])  # type: ignore[index]
        except (KeyError, IndexError, TypeError) as exc:
            raise UpstreamError("Unexpected LLM response shape") from exc


class OllamaLlm:
    """Local Ollama. The answer is streamed, so `timeout_s` limits how long the model may be
    silent, not how long it may take: a slow computer gets its answer instead of a timeout."""

    def __init__(self, base_url: str, model: str, timeout_s: float = 120) -> None:
        self.name = f"ollama/{model}"
        self._url = base_url.rstrip("/") + "/api/chat"
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=10))
        self._model = model

    async def complete(
        self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 800
    ) -> str:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": True,
            "options": {"temperature": 0.2, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        parts: list[str] = []
        try:
            async with self._client.stream("POST", self._url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise UpstreamError(f"Ollama failed: {chunk['error']}")
                    parts.append(str(chunk["message"]["content"]))
                    if chunk.get("done"):
                        return "".join(parts)
        except httpx.HTTPStatusError as exc:
            raise UpstreamError(f"Ollama request failed: {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            raise UpstreamError(f"Ollama request failed: {type(exc).__name__}") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise UpstreamError("Unexpected Ollama response shape") from exc
        raise UpstreamError("Ollama stopped in the middle of an answer")


class FakeLlm:
    """Deterministic, offline stand-in for tests, CI and demos (CLIPZH_LLM_PROVIDER=fake).

    * translation prompts: returns a JSON list echoing each numbered line
    * explanation prompts: cites the first numbered source, or reports none found
    """

    name = "fake-llm"

    async def complete(
        self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 800
    ) -> str:
        if "TRANSLATE" in system:
            lines = re.findall(r"^\d+\.\s*(.+)$", user, flags=re.MULTILINE)
            return json.dumps({"translations": [f"[EN] {ln}" for ln in lines]}, ensure_ascii=False)
        sources = re.findall(r"^\[(\d+)\]\s*(.+)$", user, flags=re.MULTILINE)
        if not sources:
            return "NO_RELEVANT_SOURCES"
        n, title = sources[0]
        return f"This sentence uses the pattern described in {title.strip()} [{n}]."
