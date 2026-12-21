# syntax=docker/dockerfile:1.7
#
# Targets:
#   api         FastAPI server; also runs migrations and seeding (no model runtimes)
#   worker      CPU worker: faster-whisper, PaddleOCR (CPU) and Tesseract
#   worker-gpu  CUDA worker: faster-whisper on CUDA, PaddleOCR GPU build
#
# Model weights are not baked in; they download on first use into CLIPZH_MODEL_CACHE_DIR
# (mount a volume there). Everything runs as uid 10001.

ARG UBUNTU_IMAGE=ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ARG CUDA_IMAGE=nvidia/cuda:12.6.3-cudnn-runtime-ubuntu24.04@sha256:8aef630a54bc5c5146ae5ce68e6af5caa3df0fb690bb91544175c91f307e4356
ARG UV_IMAGE=astral/uv:0.11.32@sha256:df4cae8f3a96d175e2e5f992e597550000edbe78fdc2594d5cd8de1a217f504c
ARG HSK_URL=https://raw.githubusercontent.com/drkameleon/complete-hsk-vocabulary/main/complete.min.json

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- shared base layers
FROM ${UBUNTU_IMAGE} AS runtime-base
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    CLIPZH_TMP_DIR=/tmp/clipzh \
    CLIPZH_CACHE_DIR=/opt/clipzh/cache \
    CLIPZH_MODEL_CACHE_DIR=/models
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3.12 ffmpeg ca-certificates tini \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /app clipzh \
 && mkdir -p /app /models /tmp/clipzh && chown clipzh:clipzh /models /tmp/clipzh
WORKDIR /app

FROM runtime-base AS build-base
COPY --from=uv /uv /usr/local/bin/uv
COPY --chmod=0755 docker/with-extra-ca.sh /usr/local/bin/with-extra-ca
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3.12 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
COPY pyproject.toml uv.lock README.md ./

# HSK 3.0 word list (MIT), fetched at build time so seeding works offline.
FROM build-base AS reference-data
ARG HSK_URL
ADD ${HSK_URL} /opt/clipzh/cache/hsk_complete.min.json

# ---------------------------------------------------------------- api
FROM build-base AS build-api
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=extra_ca \
    with-extra-ca uv sync --frozen --no-dev --no-install-project
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=extra_ca \
    with-extra-ca uv sync --frozen --no-dev --no-editable

FROM runtime-base AS api
COPY --from=build-api /opt/venv /opt/venv
COPY --from=reference-data --chmod=0755 /opt/clipzh/cache /opt/clipzh/cache
COPY alembic.ini ./
COPY alembic ./alembic
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s \
  CMD python3.12 -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status != 200)"
ENTRYPOINT ["tini", "--"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20"]

# ---------------------------------------------------------------- worker (CPU)
FROM build-base AS build-worker
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=extra_ca \
    with-extra-ca uv sync --frozen --no-dev --no-install-project --extra asr --extra ocr
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=extra_ca \
    with-extra-ca uv sync --frozen --no-dev --no-editable --extra asr --extra ocr

FROM runtime-base AS worker
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-chi-sim libgomp1 libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build-worker /opt/venv /opt/venv
ENV HOME=/tmp/clipzh PADDLE_PDX_CACHE_HOME=/models/paddlex
USER 10001
EXPOSE 9100
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s \
  CMD ["arq", "--check", "app.workers.main.WorkerSettings"]
ENTRYPOINT ["tini", "--"]
CMD ["arq", "app.workers.main.WorkerSettings"]

# ---------------------------------------------------------------- worker (CUDA)
FROM ${CUDA_IMAGE} AS worker-gpu
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    HOME=/tmp/clipzh \
    CLIPZH_TMP_DIR=/tmp/clipzh \
    CLIPZH_CACHE_DIR=/opt/clipzh/cache \
    CLIPZH_MODEL_CACHE_DIR=/models \
    CLIPZH_DEVICE=cuda \
    PADDLE_PDX_CACHE_HOME=/models/paddlex
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3.12 ffmpeg ca-certificates tini tesseract-ocr tesseract-ocr-chi-sim \
      libgomp1 libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/* \
 && (userdel -r ubuntu 2>/dev/null || true) \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /app clipzh \
 && mkdir -p /app /models /tmp/clipzh && chown clipzh:clipzh /models /tmp/clipzh
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY --chmod=0755 docker/with-extra-ca.sh /usr/local/bin/with-extra-ca
COPY pyproject.toml uv.lock README.md ./
COPY app ./app
# PyPI's paddlepaddle is CPU-only: swap in the CUDA 12.6 build from Paddle's index.
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=extra_ca \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=python3.12 UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    with-extra-ca uv sync --frozen --no-dev --no-editable --extra asr --extra ocr \
 && PADDLE_VERSION=$(/opt/venv/bin/python -c "import importlib.metadata as m; print(m.version('paddlepaddle'))") \
 && uv pip uninstall --python /opt/venv/bin/python paddlepaddle \
 && with-extra-ca uv pip install --python /opt/venv/bin/python --index-strategy unsafe-best-match \
      --extra-index-url https://www.paddlepaddle.org.cn/packages/stable/cu126/ \
      "paddlepaddle-gpu==${PADDLE_VERSION}" \
 && rm /usr/local/bin/uv /usr/local/bin/with-extra-ca
USER 10001
EXPOSE 9100
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s \
  CMD ["arq", "--check", "app.workers.main.WorkerSettings"]
ENTRYPOINT ["tini", "--"]
CMD ["arq", "app.workers.main.WorkerSettings"]
