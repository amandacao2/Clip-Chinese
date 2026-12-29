#!/usr/bin/env bash
# Run the whole app on this computer, without Docker: ./start.sh
#
# The first run downloads what is missing (into this folder, ~/.clip-chinese and uv's cache).
# Later runs start in seconds. Your account, clips and cards are kept in ~/.clip-chinese.
#
#   ./start.sh --import-docker   first copy everything over from the Docker version
set -euo pipefail
cd "$(dirname "$0")"

import=false
case ${1:-} in
  "") ;;
  --import-docker) import=true ;;
  *) echo "Usage: ./start.sh [--import-docker]" >&2; exit 2 ;;
esac
step() { printf '\n== %s\n' "$1"; }

# uv brings its own Python, so nothing on this computer has to match.
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  step "Installing uv (runs the Python side)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

step "Checking the app's packages"
(cd backend && uv sync --quiet --no-dev --extra local)

if [[ ! -f frontend/dist/index.html ]] ||
  [[ -n $(find frontend/src frontend/public frontend/index.html frontend/package-lock.json \
    -newer frontend/dist/index.html -print -quit) ]]; then
  step "Building the web pages"
  # vite needs Node 22.12 or newer; use a private copy if there is none.
  npm=(npm)
  if ! node -e 'const [a, b] = process.versions.node.split(".");
      process.exit(a > 22 || (a == 22 && b >= 12) ? 0 : 1)' 2>/dev/null; then
    npm=(uvx --quiet --from "nodejs-wheel>=24,<25" npm)
  fi
  (cd frontend && "${npm[@]}" ci --no-fund --no-audit --loglevel=error && "${npm[@]}" run --silent build)
fi

# Translations and grammar notes come from Ollama (unless other providers were configured).
if [[ ${CLIPZH_LLM_PROVIDER:-ollama} == ollama ]]; then
  step "Checking Ollama"
  api=${CLIPZH_LLM_BASE_URL:-http://localhost:11434}
  answers() { curl -fsS --max-time 5 "$api/api/version" >/dev/null 2>&1; }
  if ! answers && [[ -d /Applications/Ollama.app ]]; then
    open -a Ollama
    for _ in $(seq 30); do answers && break; sleep 1; done
  fi
  if answers; then
    have=$(curl -fsS "$api/api/tags")
    for model in "${CLIPZH_LLM_MODEL:-qwen2.5:3b}" "${CLIPZH_EMBEDDING_MODEL:-bge-m3}"; do
      if [[ $have != *"\"$model\""* && $have != *"\"$model:latest\""* ]]; then
        echo "Downloading $model"
        curl -fsS "$api/api/pull" -d "{\"model\":\"$model\",\"stream\":false}" >/dev/null
      fi
    done
  else
    echo "Ollama is not running, so clips will have no English translation for now."
    echo "Install it from https://ollama.com/download and open it; translations then fill in."
  fi
fi

if $import; then
  step "Copying your data from Docker"
  (cd backend && uv run --no-sync python -m app.import_docker)
fi

step "Starting"
cd backend
# The first start also downloads the speech model (about 0.5 GB).
exec uv run --no-sync python -m app.local
