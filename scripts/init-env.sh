#!/usr/bin/env bash
# Create .env from .env.example with fresh random secrets (never overwrites an existing .env).
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  echo ".env already exists; leaving it unchanged"
  exit 0
fi
rand() { openssl rand -hex "$1"; }
sed -e "s/^CLIPZH_JWT_SECRET=$/CLIPZH_JWT_SECRET=$(rand 32)/" \
    -e "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$(rand 16)/" \
    -e "s/^MINIO_ROOT_PASSWORD=$/MINIO_ROOT_PASSWORD=$(rand 16)/" \
    -e "s/^CLIPZH_DEMO_PASSWORD=$/CLIPZH_DEMO_PASSWORD=$(rand 6)/" \
    .env.example > .env
chmod 600 .env
echo "Created .env. Demo login: $(grep ^CLIPZH_DEMO_EMAIL= .env | cut -d= -f2) / $(grep ^CLIPZH_DEMO_PASSWORD= .env | cut -d= -f2)"
