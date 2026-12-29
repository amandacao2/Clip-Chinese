# Clip → 中文

Upload a short Mandarin clip (a screen recording, a Douyin/Bilibili/Shorts export, any
audio or video file you own) and get a study pack: a timed transcript built from speech
recognition **and** the burned-in subtitles, word-by-word pinyin and translations,
grammar explanations grounded in a curated knowledge base with citations,
and flashcards that play the original audio, scheduled with FSRS and exportable to Anki.

The app never scrapes or downloads from Instagram, Douyin, Bilibili or any other
platform. Input is always a file you upload.

![Upload a clip, study the transcript, make cards and review them](docs/images/flow.gif)

| Transcript with pinyin, word popover, explanation and clip stats | Review with keyboard shortcuts |
| --- | --- |
| ![Clip page](docs/images/clip.png) | ![Review](docs/images/review.png) |
| **Upload, with a name and an icon** | **Library and live processing status** |
| ![Upload](docs/images/upload.png) | ![Library](docs/images/library.png) |
| **New words as flashcards** | **The back, with pinyin and translation** |
| ![New word](docs/images/vocab.png) | ![New word, flipped](docs/images/vocab-back.png) |
| **All cards, with Anki/CSV export** | |
| ![Cards](docs/images/cards.png) | |

<sub>Screenshots come from the offline test configuration (`fake` ASR and LLM providers,
Tesseract OCR), so the English lines are the fake provider's `[EN] …` placeholder rather
than real translations.</sub>

## Contents

- [Quick start](#quick-start)
- [Features](#features)
- [Architecture](#architecture)
- [CPU and GPU setup](#cpu-and-gpu-setup)
- [Configuration](#configuration)
- [Kubernetes](#kubernetes)
- [Development](#development)
- [Evaluation](#evaluation)
- [Design decisions](#design-decisions)
- [Limitations](#limitations)

## Quick start

### On your own computer, without Docker

With [Ollama](https://ollama.com/download) installed (for the translations):

```bash
./start.sh
```

Open <http://localhost:8080> and register an account. The first run takes a few minutes: it
downloads the packages and the speech model. Later runs start in seconds. Ctrl+C stops
everything; nothing keeps running in the background, except Ollama.

Coming from the Docker version, copy your account, clips and cards over once with Docker
running: `./start.sh --import-docker`. The Docker data is kept until you delete it.

This is one Python process ([`app/local.py`](backend/app/local.py)) with a small Postgres next
to it. The queue is in memory, media is in a folder, and all of it is in `~/.clip-chinese`. On a
Mac with Apple silicon, speech recognition runs on the graphics chip (Whisper large-v3-turbo
through MLX) and subtitles are read by macOS itself (Vision), which containers can't use.
Elsewhere it uses faster-whisper on the processor, and needs Tesseract with `chi_sim` for
subtitles. The `CLIPZH_*` settings below work here too, from the environment.

### With Docker

Requirements: Docker with Compose v2, `make`, `openssl`, ~8 GB disk for images and
models (see [Disk space](#disk-space)).

```bash
make up
```

`make up` creates `.env` from `.env.example` with random secrets, builds the images,
starts Postgres, Redis, MinIO, Ollama, the API, a CPU worker and the web app, runs the
migrations and seeds the grammar knowledge base and a demo account with one clip. It
prints the demo login when it is done; open
<http://localhost:8080>.

The first run downloads models (Ollama `qwen2.5:3b` and `bge-m3`, faster-whisper
`small`, PaddleOCR), so the demo clip takes a few minutes to finish. To use
OpenAI instead of Ollama, set in `.env`:

```bash
COMPOSE_PROFILES=
CLIPZH_LLM_PROVIDER=openai
CLIPZH_LLM_BASE_URL=https://api.openai.com/v1
CLIPZH_LLM_MODEL=gpt-4o-mini
CLIPZH_LLM_API_KEY=sk-...
CLIPZH_EMBEDDING_PROVIDER=openai
CLIPZH_EMBEDDING_BASE_URL=https://api.openai.com/v1
CLIPZH_EMBEDDING_MODEL=text-embedding-3-small
```

### Using the Ollama app on your computer

With Docker Desktop, the app can use an [Ollama](https://ollama.com/download) installed on
the computer instead of one in Docker. On Apple silicon this is much faster, because
containers can't use the Mac's GPU. Install and open Ollama, then:

```bash
make use-local-ollama   # points .env at it and downloads the models
make up
```

Ollama has to be running whenever the app is. Models an earlier `make up` downloaded
inside Docker are no longer used; `docker volume rm clip-chinese_ollama` frees their space
(the prefix is the name of the folder you cloned into).

### Disk space

| | Approximate size |
| --- | --- |
| App, worker and web images | 2.3 GB |
| Postgres, Redis and MinIO images | 0.9 GB |
| Ollama in Docker (CPU-only build) | 0.25 GB |
| Ollama models (`qwen2.5:3b`, `bge-m3`) | 3.1 GB |
| Speech and subtitle models | 0.5 GB |

`make clean` deletes Docker's build cache (for all projects, after asking) and images that
newer builds replaced. It keeps your account, clips and downloaded models. To save more:

- `CLIPZH_LLM_MODEL=qwen2.5:1.5b` saves about 0.9 GB; translations get rougher.
- `CLIPZH_WHISPER_MODEL=base` saves about 0.3 GB; transcripts get less accurate.

Other targets: `make down`, `make clean`, `make logs`, `make seed`, `make e2e` (Playwright against the
running stack), `make up-gpu`, `make help`.

## Features

**Upload.** Drop or choose a file, give it a name and an emoji as its icon, and upload it.
A file over 200 MB or 5 minutes (up to 400 MB and 10 minutes) is split in half into two
clips, each processed on its own. The streams are copied, not re-encoded, so splitting
takes seconds; the cut is at the video keyframe nearest to the middle. Your clips and their
progress are on the Library page.

**Transcription.** Audio goes through faster-whisper (Mandarin, beam search, VAD). If
the clip has video, frames from the bottom 40% are sampled at 2.5 fps and read with
PaddleOCR; captions are tracked across frames (fuzzy matching tolerates flicker and
single misreads, a majority vote picks the text, static overlays such as usernames are
dropped as watermarks). The two tracks are merged per segment: near-identical lines take
the caption wording and ASR punctuation; partial matches are aligned character by
character, each difference going to the more confident source; disagreements keep the
more confident source; confident captions with no speech are kept. Every segment records
its source and both raw readings, and can be edited (it is then re-analysed).

**Analysis.** OpenCC normalises to Simplified, jieba segments with a slang dictionary, and
compounds jieba invents that are not in the lexicon are split back into dictionary words.
pypinyin gives tone-marked pinyin and CC-CEDICT the translations (the entry whose reading
matches the context wins). The dictionary is a file in the image that is read while a clip
is analysed: the database only holds the words that occur in your clips, with their
translations. A clip can be
opened at this point. A second job then translates the lines with the LLM and embeds them for
grammar retrieval, a few at a time. If the LLM is down, the clip stays usable and the missing
lines are tried again every few minutes.

**Grammar explanations.** 83 Markdown grammar points (61 standard, 22 colloquial/internet
usages such as 绝了, 饿死了, yyds, 躺平) are chunked and stored with embeddings in
pgvector. Retrieval fuses dense similarity, Postgres full-text and trigram search with
reciprocal rank fusion, then reranks with explicit pattern markers (e.g. `越…越`). The LLM
must cite sources by number; answers that cite nothing valid are discarded, and when
nothing relevant is retrieved the app says so instead of generating. Explanations are
cached per (user, sentence hash, model).

**Study.** Clicking a word shows its pinyin and translation, and adds a card (the
sentence with the word highlighted, the translation and an MP3 snippet cut from the clip
with 300 ms padding) or marks the word as ignored. The Vocabulary page deals every new
word from your clips as a flashcard: click or press Space to flip it, → when you know
it, ← when you don't. Missed words get a star and are shuffled back in; the star goes
away when you get the word right, or when you click it. Words are coloured by state
(new, learning, known). Reviews use FSRS (`py-fsrs`), with interval previews on each
button, Space to reveal and 1–4 to grade; every card is listed below the review. "Copy
transcript" copies a clip's plain Chinese text, one line per sentence. Exports: Anki
`.apkg` (genanki, with audio, stable note IDs so re-imports update) and CSV.

**Accounts.** Email and password (argon2id), short-lived JWT access tokens and rotating
refresh tokens in an httpOnly, SameSite=strict cookie. Every query is scoped to the user.

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>React + TanStack Query] -->|/api| W[web<br/>nginx]
  W --> A[api<br/>FastAPI]
  B -->|presigned GET| S[(MinIO / S3)]
  A --> P[(Postgres 16<br/>+ pgvector)]
  A --> R[(Redis)]
  A --> S
  A -->|explain| L[LLM / embeddings<br/>OpenAI-compatible or Ollama]
  R -->|arq queue| K[worker]
  K --> P
  K --> S
  K --> L
  K --> M[faster-whisper<br/>PaddleOCR / Tesseract<br/>ffmpeg]
  KEDA -.->|queue depth| A
  KEDA -.->|scales| K
```

Upload flow: the API spools the upload to disk, checks size, magic bytes and duration
with ffprobe, splits it in two if it is over the limits of one clip, stores it in object
storage, records the clip and a job (for each half), and enqueues it (`202 Accepted`). The worker runs the stages `extract_audio → transcribe → ocr → merge →
analyze`, updating the job's stage and progress, which the web app polls, and then queues
`translate_clip`. Jobs are
idempotent (keyed by clip and attempt, segments replaced in one transaction), retried
with backoff, time-limited, and a reconcile cron re-enqueues jobs orphaned by a crash.

```
backend/
  app/api          HTTP layer: routers, dependencies, problem+json errors
  app/services     business logic (pipeline, merge, NLP, retrieval, SRS, export …)
  app/providers    ASR, OCR, LLM, embeddings, object storage, behind protocols
  app/models       SQLAlchemy 2 models;  alembic/ migrations
  app/workers      arq worker settings, queue helpers
  app/seed         grammar KB and demo seeding
  app/resources    grammar KB (Markdown), slang dictionary, demo clip
  evals/           evaluation harness
frontend/          React 19 + TypeScript + Vite + Tailwind; e2e/ Playwright
deploy/helm/       Helm chart;  deploy/smoke-test.sh
compose.yaml       local stack (compose.gpu.yaml for the CUDA worker)
```

API (all under `/api/v1`, JSON, errors as RFC 9457 `application/problem+json` with a
request ID, cursor pagination, OpenAPI at `/api/v1/docs`):

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`; `GET /auth/me` |
| Clips | `POST /clips` (multipart, 202), `GET /clips`, `GET/DELETE /clips/{id}`, `POST /clips/{id}/retry` |
| Transcript | `GET /clips/{id}/transcript`, `GET /clips/{id}/analysis`, `PATCH /segments/{id}` |
| Grammar | `POST /sentences/{id}/explain` |
| Cards, reviews | `POST/GET /cards`, `DELETE /cards/{id}`, `GET /reviews/due`, `POST /reviews/{card_id}` |
| Word states | `GET /vocab/new`, `PATCH /vocab/{word}` (words from your clips only) |
| Export | `GET /export/anki`, `GET /export/csv` |
| Ops | `GET /healthz`, `/readyz`, `/metrics` (Prometheus), `GET /api/v1/internal/queue` (cluster-only) |

Auth (per client IP), upload and explain (per user) endpoints are rate limited in Redis.

## CPU and GPU setup

| | CPU (`make up`) | NVIDIA GPU (`make up-gpu`) |
| --- | --- | --- |
| Worker image | `worker`: faster-whisper (CTranslate2), PaddleOCR on ONNX Runtime, Tesseract | `worker-gpu`: CUDA 12.6 + cuDNN, faster-whisper on CUDA, `paddlepaddle-gpu` |
| Default Whisper model | `small` | `large-v3` |
| Needs | 4+ cores, 8 GB RAM | NVIDIA driver + Container Toolkit |

`CLIPZH_DEVICE=auto` picks CUDA when available. Lighter options: `CLIPZH_OCR_PROVIDER=tesseract`
(no OCR model download, worse on stylised fonts), `CLIPZH_WHISPER_MODEL=base`, or
`CLIPZH_OCR_PROVIDER=none` for audio-only use. Models download on first use into the
`models` volume (`CLIPZH_MODEL_CACHE_DIR`).

Building behind a TLS-intercepting proxy: `EXTRA_CA_FILE=/path/to/ca.pem make up` passes
the CA to the image builds as a BuildKit secret; it never ends up in an image.

## Configuration

Every setting is an environment variable `CLIPZH_<NAME>` (see
[`backend/app/core/config.py`](backend/app/core/config.py)). With `CLIPZH_ENV=prod` the
app refuses to start with the development JWT secret or wildcard CORS.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CLIPZH_ENV` | `dev` | `dev`, `test` or `prod` |
| `CLIPZH_DATABASE_URL` | `postgresql+asyncpg://clipzh:clipzh@localhost:5432/clipzh` | Postgres with pgvector |
| `CLIPZH_REDIS_URL` | `redis://localhost:6379/0` | queue, rate limits |
| `CLIPZH_S3_ENDPOINT_URL` / `_PUBLIC_ENDPOINT_URL` | `http://localhost:9000` / same | object storage, and the host browsers use for presigned URLs |
| `CLIPZH_S3_BUCKET`, `_ACCESS_KEY`, `_SECRET_KEY`, `_REGION` | `clipzh-media`, … | object storage |
| `CLIPZH_PRESIGN_TTL_S` | `3600` | presigned URL lifetime |
| `CLIPZH_JWT_SECRET` | dev placeholder | signing key (required in prod) |
| `CLIPZH_ACCESS_TOKEN_TTL_S` / `_REFRESH_TOKEN_TTL_S` | `900` / `2592000` | token lifetimes |
| `CLIPZH_CORS_ORIGINS` | `http://localhost:5173` | comma-separated origins (compose sets the public URL) |
| `CLIPZH_COOKIE_SECURE` | `false` | set `true` behind HTTPS |
| `CLIPZH_RATE_LIMIT_AUTH` / `_UPLOAD` / `_EXPLAIN` | `10/60`, `20/3600`, `30/60` | requests / seconds |
| `CLIPZH_MAX_UPLOAD_BYTES` / `CLIPZH_MAX_DURATION_S` | 200 MB / `300` | limits of one clip; uploads up to twice that are split into two (raise `MAX_UPLOAD_SIZE` on the web container too) |
| `CLIPZH_JOB_TIMEOUT_S`, `_JOB_MAX_TRIES`, `_WORKER_CONCURRENCY` | `1800`, `3`, `2` | worker behaviour |
| `CLIPZH_ASR_PROVIDER` | `faster_whisper` | `mlx` (Apple silicon, not in containers) or `fake` (tests) |
| `CLIPZH_MLX_WHISPER_MODEL` | `mlx-community/whisper-large-v3-turbo-q4` | model for `mlx` |
| `CLIPZH_MEDIA_DIR`, `CLIPZH_WEB_DIR` | unset | keep media in a folder instead of S3; serve the built frontend from the API |
| `CLIPZH_WHISPER_MODEL`, `_WHISPER_COMPUTE_TYPE` | `small`, `auto` | any faster-whisper model |
| `CLIPZH_OCR_PROVIDER` | `paddle` | `paddle`, `apple` (macOS), `tesseract`, `none`, `fake` |
| `CLIPZH_PADDLE_OCR_MODEL`, `CLIPZH_OCR_THREADS` | `small`, `4` | PP-OCRv6 size on CPUs (`tiny`, `small`, `medium`; `medium` is many times slower), cores used |
| `CLIPZH_OCR_MAX_WIDTH` | `720` | wider frames are scaled down before OCR |
| `CLIPZH_OCR_FPS`, `CLIPZH_OCR_BAND` | `2.5`, `0.4` | frame sampling rate, bottom share of the frame read |
| `CLIPZH_DEVICE` | `auto` | `auto`, `cpu`, `cuda` |
| `CLIPZH_MODEL_CACHE_DIR` | unset | where model weights are cached |
| `CLIPZH_LLM_PROVIDER`, `_BASE_URL`, `_MODEL`, `_API_KEY` | `openai`, OpenAI URL, `gpt-4o-mini` | translation and explanations (`openai` means any OpenAI-compatible API; also `ollama`, `fake`) |
| `CLIPZH_EMBEDDING_PROVIDER`, `_MODEL`, `_BASE_URL`, `_API_KEY` | `sentence_transformers`, `BAAI/bge-m3` | `openai`, `ollama`, `fake` also available; vectors are 1024-d |
| `CLIPZH_API_LOCAL_EMBEDDER` | `false` | load sentence-transformers in the API, to explain sentences without a stored vector |
| `CLIPZH_RETRIEVAL_MIN_SCORE`, `_MIN_DENSE` | `0.3`, `0.6` | grammar retrieval cut-offs (below them the app abstains) |
| `CLIPZH_JIEBA_USER_DICT`, `CLIPZH_CEDICT_PATH` | bundled | reference data overrides |
| `CLIPZH_DEMO_EMAIL`, `CLIPZH_DEMO_PASSWORD` | `demo@clipzh.app`, unset | demo account (skipped without a password) |
| `CLIPZH_LOG_LEVEL`, `CLIPZH_LOG_JSON` | `INFO`, `true` | structured JSON logs with request IDs |

## Kubernetes

```bash
helm install clipzh deploy/helm/clipzh -n clipzh --create-namespace \
  --set publicUrl=https://clipzh.example.com \
  --set ingress.enabled=true --set ingress.host=clipzh.example.com \
  --set ingress.mediaHost=media.clipzh.example.com \
  --set minio.publicEndpoint=https://media.clipzh.example.com \
  --set secrets.llmApiKey=sk-... --set keda.enabled=true
```

The chart deploys the API (HPA on CPU, PDB, startup/liveness/readiness probes), workers
(KEDA `ScaledObject` on the API's queue-depth endpoint, scaling to zero; optional GPU
requests and a shared ReadWriteMany model cache), the web front end, and Postgres
(pgvector), Redis and MinIO StatefulSets, each replaceable by an external service.
Migrations run as a Helm hook Job after install and before every upgrade; a seed Job
follows. Secrets are generated on first install and kept on upgrades, or supplied via
`secrets.existingSecret`. All pods run as non-root with read-only root filesystems and
no capabilities. See [`values.yaml`](deploy/helm/clipzh/values.yaml).

CI deploys the chart to kind with KEDA, upgrades it, and runs
[`deploy/smoke-test.sh`](deploy/smoke-test.sh) and the Playwright test against it.

## Development

```bash
make install           # uv sync + npm ci
make dev-deps          # Postgres, Redis, MinIO on localhost with development credentials
cd backend && cp .env.example .env
uv run alembic upgrade head && uv run python -m app.seed
uv run uvicorn --factory app.main:create_app --reload        # API on :8000
uv run arq app.workers.main.WorkerSettings                    # worker
cd frontend && npm run dev                                    # web on :5173
make check             # ruff, mypy --strict, ESLint, Prettier, tsc, all unit tests
```

Backend tests run against real Postgres, Redis and MinIO (Testcontainers, or the URLs in
`CLIPZH_TEST_DATABASE_URL`, `CLIPZH_TEST_REDIS_URL`, `CLIPZH_TEST_S3_ENDPOINT`); service
layer coverage is gated at 80% (currently 93%). For model-free local runs use
`CLIPZH_ASR_PROVIDER=fake CLIPZH_OCR_PROVIDER=tesseract CLIPZH_LLM_PROVIDER=fake
CLIPZH_EMBEDDING_PROVIDER=fake`. pre-commit hooks run the linters.

CI (`.github/workflows`): lint, type-check, tests with coverage gate, evaluations with
thresholds, dependency audits (pip-audit, npm audit) and a Trivy image scan, image build,
kind deploy with smoke and e2e tests; pushes to `main` publish images to GHCR; `v*` tags
publish versioned images (including the CUDA worker) and a GitHub release with the
packaged chart.

## Evaluation

`backend/evals` renders synthetic clips (espeak-ng speech with burned-in subtitles over a
busy background and a watermark in the subtitle band), runs the production
extraction/ASR/OCR/tracking/merge code on them, and scores grammar retrieval on 30
labelled sentences (26 with an expected grammar point, 4 where the right answer is to
abstain). See [backend/evals/README.md](backend/evals/README.md).

| Metric | Result | CI threshold |
| --- | --- | --- |
| OCR CER (Tesseract) | 1.6% | ≤ 8% |
| ASR CER (faster-whisper `small`, espeak-ng voice) | 18.7% | ≤ 40% |
| Merged CER | 3.9% | ≤ 12% |
| Grammar retrieval hit@1 / hit@3 / MRR | 0.85 / 1.00 / 0.92 | ≥ 0.75 / 0.90 / 0.80 |
| Correct abstentions | 0.75 | ≥ 0.50 |

Retrieval numbers use the model-free hashing embedder, so they measure the lexical, trigram
and marker signals; bge-m3 adds the dense signal on top. The ASR and merged rows come
from the `evals` CI job, whose summary lists each clip's reference next to the ASR output. espeak-ng's
robotic Mandarin makes ASR CER a pessimistic bound; merging with the subtitle track is
what brings the final transcript close to the OCR figure.

## Design decisions

- **Two transcripts, merged per segment.** Burned-in subtitles are usually exact but
  miss timing and anything off-screen; ASR has timing and coverage but mishears slang and
  names. Keeping both readings, the merge decision and confidences on each segment makes
  errors explainable and editable.
- **Hybrid retrieval with explicit markers.** Grammar patterns are lexical (`把`,
  `越…越`, `连…都`), which dense embeddings blur. Markers in the knowledge base give a
  precise signal, dense similarity catches paraphrases, and the abstention threshold
  makes "nothing relevant" a first-class answer instead of a hallucinated explanation.
- **Citations are enforced, not requested.** An LLM answer that cites no valid source is
  dropped and replaced by the "no matching grammar note" message.
- **Models in workers only.** The API stays small and fast to scale; it reads the
  vectors workers stored with each sentence.
- **arq + KEDA on a custom metric.** arq stores its queue as a sorted set, which KEDA's
  Redis list scaler can't read, so the API exposes the queue depth for KEDA's metrics-api
  scaler (and Prometheus).
- **Providers behind protocols.** ASR, OCR, LLM, embeddings and storage each have real
  and fake implementations selected by configuration, so tests, CI and the evals run
  without GPUs or API keys while production uses real models.
- **Own data-store manifests in the chart** rather than third-party subcharts, so the
  images are pinned by digest and every pod runs with the same hardened security context.

## Limitations

- OCR expects horizontal subtitles near the bottom of the frame; vertical text, karaoke
  effects or captions placed elsewhere are not read (lower `CLIPZH_OCR_BAND` or raise it).
- Tesseract confuses visually similar characters with high confidence (e.g. 真/吉 in
  the demo clip); PaddleOCR is the default for that reason.
- ASR is Mandarin-only; dialects and heavy code-switching transcribe poorly.
- Translation and explanation quality depend on the configured LLM; small local models
  are noticeably weaker than hosted ones.
- Uploads are capped at 10 minutes and 400 MB (configurable), and a split can fall in the
  middle of a sentence. There is no per-user storage
  quota or email verification/password reset flow.
- The CUDA worker image is built in CI but has not been exercised on GPU hardware as part
  of CI.
- Grammar coverage is 83 points; sentences outside them get an honest "no matching note".

## Data and licences

CC-CEDICT (CC BY-SA 4.0, via `pycccedict`). The grammar notes in
`backend/app/resources/grammar_kb` were written for this project.
