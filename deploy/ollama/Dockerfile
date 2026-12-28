# syntax=docker/dockerfile:1.7
#
# CPU-only Ollama. The official image unpacks to several GB, nearly all of it CUDA, MLX and
# Vulkan libraries that a CPU container (including any container on Docker Desktop for Mac)
# can't use. This streams the official release and unpacks only the CPU runtime, so the GPU
# libraries never reach the disk. compose.gpu.yaml uses the official image instead.

ARG UBUNTU_IMAGE=ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391

FROM ${UBUNTU_IMAGE} AS download
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl zstd \
 && rm -rf /var/lib/apt/lists/*
ARG OLLAMA_VERSION=0.40.22
ARG OLLAMA_RELEASES=https://github.com/ollama/ollama/releases/download
ARG TARGETARCH
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN --mount=type=secret,id=extra_ca \
    if [ -s /run/secrets/extra_ca ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/ca.pem; \
      export CURL_CA_BUNDLE=/tmp/ca.pem; \
    fi; \
    mkdir -p /out/usr; \
    curl -fsSL "${OLLAMA_RELEASES}/v${OLLAMA_VERSION}/ollama-linux-${TARGETARCH}.tar.zst" \
      | tar --zstd -x -C /out/usr --exclude='cuda_*' --exclude='mlx_*' --exclude='rocm_*' \
          --exclude='vulkan' --exclude='include'; \
    test -x /out/usr/bin/ollama; \
    test -x /out/usr/lib/ollama/llama-server

FROM ${UBUNTU_IMAGE}
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates libstdc++6 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=download /out/usr /usr
ENV OLLAMA_HOST=0.0.0.0:11434
EXPOSE 11434
ENTRYPOINT ["/usr/bin/ollama"]
CMD ["serve"]
