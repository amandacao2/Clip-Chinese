# syntax=docker/dockerfile:1.7
#
# Targets:
#   api         FastAPI server; also runs migrations and seeding (no model runtimes)
#   worker      CPU worker: faster-whisper, PaddleOCR (on ONNX Runtime) and Tesseract
#   worker-gpu  CUDA worker: faster-whisper on CUDA, PaddleOCR GPU build
#
# Model weights are not baked in; they download on first use into CLIPZH_MODEL_CACHE_DIR
# (mount a volume there). Everything runs as uid 10001.

ARG UBUNTU_IMAGE=ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ARG CUDA_IMAGE=nvidia/cuda:12.6.3-cudnn-runtime-ubuntu24.04@sha256:8aef630a54bc5c5146ae5ce68e6af5caa3df0fb690bb91544175c91f307e4356
ARG UV_IMAGE=astral/uv:0.11.32@sha256:df4cae8f3a96d175e2e5f992e597550000edbe78fdc2594d5cd8de1a217f504c
ARG HSK_URL=https://raw.githubusercontent.com/drkameleon/complete-hsk-vocabulary/main/complete.min.json

FROM ${UV_IMAGE} AS uv

# HSK 3.0 word list (MIT), fetched at build time so seeding works offline.
FROM scratch AS reference-data
ARG HSK_URL
ADD ${HSK_URL} /cache/hsk_complete.min.json

# ---------------------------------------------------------------- shared base layers
# Dependencies are installed directly in the final stages, with uv and the project files
# bind-mounted. A separate build stage or a cache mount would leave a second and third copy
# of a multi-GB virtualenv in Docker's build cache.
FROM ${UBUNTU_IMAGE} AS runtime-base
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    CLIPZH_TMP_DIR=/tmp/clipzh \
    CLIPZH_CACHE_DIR=/opt/clipzh/cache \
    CLIPZH_MODEL_CACHE_DIR=/models
# Ubuntu's ffmpeg depends on SDL (for ffplay), which pulls in Mesa's GPU drivers and LLVM.
# Those ~190 MB are only loaded to draw on a screen, so they are dropped.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3.12 ffmpeg ca-certificates tini \
 && rm -rf /var/lib/apt/lists/* \
      /usr/lib/*-linux-gnu/libLLVM*.so* /usr/lib/*-linux-gnu/libgallium-*.so \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /app clipzh \
 && mkdir -p /app /models /tmp/clipzh && chown clipzh:clipzh /models /tmp/clipzh
WORKDIR /app

# Runtime dependencies shared by the api and the worker (stored once for both images).
FROM runtime-base AS python-base
ENV UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3.12 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
RUN --mount=from=uv,source=/uv,target=/build/uv \
    --mount=source=docker/with-extra-ca.sh,target=/build/with-extra-ca \
    --mount=source=pyproject.toml,target=/build/src/pyproject.toml \
    --mount=source=uv.lock,target=/build/src/uv.lock \
    --mount=type=secret,id=extra_ca \
    sh /build/with-extra-ca /build/uv sync --project /build/src \
      --frozen --no-dev --no-install-project

# ---------------------------------------------------------------- api
FROM python-base AS api
RUN --mount=from=uv,source=/uv,target=/build/uv \
    --mount=source=docker/with-extra-ca.sh,target=/build/with-extra-ca \
    --mount=source=pyproject.toml,target=/build/src/pyproject.toml \
    --mount=source=uv.lock,target=/build/src/uv.lock \
    --mount=source=README.md,target=/build/src/README.md \
    --mount=source=app,target=/build/src/app \
    --mount=type=secret,id=extra_ca \
    sh /build/with-extra-ca /build/uv sync --project /build/src \
      --frozen --no-dev --no-editable
COPY --from=reference-data --chmod=0755 /cache /opt/clipzh/cache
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
FROM python-base AS worker
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-chi-sim libgomp1 libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*
RUN --mount=from=uv,source=/uv,target=/build/uv \
    --mount=source=docker/with-extra-ca.sh,target=/build/with-extra-ca \
    --mount=source=pyproject.toml,target=/build/src/pyproject.toml \
    --mount=source=uv.lock,target=/build/src/uv.lock \
    --mount=type=secret,id=extra_ca \
    sh /build/with-extra-ca /build/uv sync --project /build/src \
      --frozen --no-dev --no-install-project --extra asr --extra ocr
# The app is its own small layer, so a code change doesn't store the runtimes above again.
RUN --mount=from=uv,source=/uv,target=/build/uv \
    --mount=source=docker/with-extra-ca.sh,target=/build/with-extra-ca \
    --mount=source=pyproject.toml,target=/build/src/pyproject.toml \
    --mount=source=uv.lock,target=/build/src/uv.lock \
    --mount=source=README.md,target=/build/src/README.md \
    --mount=source=app,target=/build/src/app \
    --mount=type=secret,id=extra_ca \
    sh /build/with-extra-ca /build/uv sync --project /build/src \
      --frozen --no-dev --no-editable --extra asr --extra ocr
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
    with-extra-ca uv sync --frozen --no-dev --no-editable --extra asr --extra ocr-gpu \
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
