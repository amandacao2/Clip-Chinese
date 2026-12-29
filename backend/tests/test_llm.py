import json

import httpx
import pytest
from app.core.errors import UpstreamError
from app.providers import llm as llm_mod
from app.providers.llm import OllamaLlm, OpenAICompatibleLlm


def _mock(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_openai_compatible_request_and_retry(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(llm_mod.asyncio, "sleep", lambda s: _noop())

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content))
        assert req.headers["authorization"] == "Bearer sk-test"
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "slow down"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    p = OpenAICompatibleLlm("https://api.example.com/v1", "sk-test", "m-1")
    p._client = _mock(handler)
    p._client.headers["Authorization"] = "Bearer sk-test"
    assert await p.complete("sys", "user", json_mode=True) == "hi"
    assert len(calls) == 2
    assert calls[1]["response_format"] == {"type": "json_object"}
    assert calls[1]["messages"][0] == {"role": "system", "content": "sys"}


async def _noop() -> None:
    return None


async def test_openai_non_retryable_error() -> None:
    p = OpenAICompatibleLlm("https://api.example.com/v1", "", "m")
    p._client = _mock(lambda req: httpx.Response(401, json={}))
    with pytest.raises(UpstreamError):
        await p.complete("s", "u")


async def test_ollama_request_shape() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        assert req.url.path == "/api/chat"
        chunks = [{"message": {"content": '{"ok"'}}, {"message": {"content": ": 1}"}, "done": True}]
        return httpx.Response(200, text="".join(json.dumps(c) + "\n" for c in chunks))

    p = OllamaLlm("http://ollama:11434", "qwen2.5:7b")
    p._client = _mock(handler)
    assert await p.complete("s", "u", json_mode=True) == '{"ok": 1}'
    assert seen["format"] == "json"
    assert seen["stream"] is True
    assert p.name == "ollama/qwen2.5:7b"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"error": "model not found"}),
        httpx.Response(200, text='{"error": "out of memory"}\n'),
        httpx.Response(200, text='{"message": {"content": "half an ans"}}\n'),
        httpx.Response(200, text="<html>"),
    ],
)
async def test_ollama_failures_are_reported(response: httpx.Response) -> None:
    p = OllamaLlm("http://ollama:11434", "m")
    p._client = _mock(lambda req: response)
    with pytest.raises(UpstreamError):
        await p.complete("s", "u")


async def test_ollama_not_running() -> None:
    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    p = OllamaLlm("http://ollama:11434", "m")
    p._client = _mock(refuse)
    with pytest.raises(UpstreamError):
        await p.complete("s", "u")
