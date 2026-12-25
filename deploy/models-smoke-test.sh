#!/usr/bin/env bash
# Run real (small) models in the locally built CPU images, to catch a runtime library that
# was trimmed but is needed. Expects clipzh/ollama:local and clipzh/worker:local.
set -euo pipefail

name=clipzh-models-smoke
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== Ollama: generate and embed"
docker run -d --name "$name" -p 127.0.0.1:11435:11434 clipzh/ollama:local >/dev/null
for _ in $(seq 30); do curl -fs localhost:11435/api/version && break; sleep 1; done
docker exec "$name" ollama pull smollm2:135m
docker exec "$name" ollama pull all-minilm
curl -fsS localhost:11435/api/chat -d '{"model":"smollm2:135m","stream":false,
  "messages":[{"role":"user","content":"Say hello."}],"options":{"num_predict":16}}' \
  | jq -e '.message.content | length > 0'
curl -fsS localhost:11435/api/embed -d '{"model":"all-minilm","input":["hello"]}' \
  | jq -e '.embeddings[0] | length == 384'

echo "== Worker: PaddleOCR and faster-whisper on the demo clip"
docker run --rm -i --entrypoint python clipzh/worker:local - <<'EOF'
import asyncio
from importlib.resources import files
from pathlib import Path

from app.providers.asr import FasterWhisperAsr
from app.providers.ocr import PaddleOcr
from app.services.media import extract_audio, extract_frames

clip = Path(str(files("app") / "resources/demo/hotpot-night.mp4"))
tmp = Path("/tmp/clipzh")


async def main() -> None:
    frames = await extract_frames(clip, tmp / "frames", 0.5, 0.4)
    text = " ".join(line.text for frame in PaddleOcr("cpu").read(frames) for line in frame)
    print("OCR:", text)
    assert "火锅" in text
    await extract_audio(clip, tmp / "a.wav", tmp / "a.m4a")
    print("ASR:", FasterWhisperAsr("tiny", "cpu").transcribe(tmp / "a.wav"))


asyncio.run(main())
EOF
echo "OK"
