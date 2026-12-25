#!/usr/bin/env bash
# Point the app at an Ollama installed on this computer instead of the one in Docker.
# For Docker Desktop (Mac, Windows/WSL): containers reach the host as host.docker.internal.
# Safe to re-run. Only edits .env and downloads missing models; app data is not touched.
set -euo pipefail
cd "$(dirname "$0")/.."

host_url=${OLLAMA_URL:-http://localhost:11434}
container_url=http://host.docker.internal:11434

ollama=$(command -v ollama || true)
if [[ -z $ollama && -x /Applications/Ollama.app/Contents/Resources/ollama ]]; then
  ollama=/Applications/Ollama.app/Contents/Resources/ollama
fi
if [[ -z $ollama ]]; then
  echo "Ollama is not installed. Get it from https://ollama.com/download, open it, and re-run." >&2
  exit 1
fi
if ! curl -fsS --max-time 5 "$host_url/api/version" >/dev/null 2>&1; then
  echo "Ollama is installed but not running. Open the Ollama app and re-run." >&2
  exit 1
fi

[[ -f .env ]] || ./scripts/init-env.sh

# The last assignment wins, as it does for docker compose.
get() { sed -n "s/^$1=//p" .env | tail -n 1; }
set_var() {
  local rest
  rest=$(grep -v "^$1=" .env || true)
  printf '%s\n%s=%s\n' "$rest" "$1" "$2" > .env
}

if [[ $(get CLIPZH_LLM_PROVIDER) != ollama ]]; then
  set_var CLIPZH_LLM_PROVIDER ollama
  set_var CLIPZH_LLM_MODEL qwen2.5:3b
fi
# "fake" is the built-in matcher that needs no model; leave it if it was chosen.
case $(get CLIPZH_EMBEDDING_PROVIDER) in
  ollama | fake) ;;
  *)
    set_var CLIPZH_EMBEDDING_PROVIDER ollama
    set_var CLIPZH_EMBEDDING_MODEL bge-m3
    ;;
esac

llm=$(get CLIPZH_LLM_MODEL)
"$ollama" pull "${llm:-qwen2.5:3b}"
if [[ $(get CLIPZH_EMBEDDING_PROVIDER) == ollama ]]; then
  embedding=$(get CLIPZH_EMBEDDING_MODEL)
  "$ollama" pull "${embedding:-bge-m3}"
fi

set_var COMPOSE_PROFILES ""
set_var CLIPZH_LLM_BASE_URL "$container_url"
set_var CLIPZH_EMBEDDING_BASE_URL "$container_url"

# Containers only; the volume with any models Docker already downloaded is kept.
docker compose --profile ollama rm -sf ollama ollama-pull >/dev/null 2>&1 || true

echo "The app now uses the Ollama on this computer. Start it with: make up"
