.DEFAULT_GOAL := help
SHELL := /bin/bash

BACKEND := cd backend &&
FRONTEND := cd frontend &&

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Install backend and frontend deps
	$(BACKEND) uv sync
	$(FRONTEND) npm ci

lint: ## Lint and format-check everything
	$(BACKEND) uv run ruff check . && uv run ruff format --check .
	$(FRONTEND) npm run -s lint && npm run -s format:check

typecheck: ## mypy strict + tsc strict
	$(BACKEND) uv run mypy
	$(FRONTEND) npm run -s typecheck

test: ## Unit tests
	$(BACKEND) uv run pytest -q
	$(FRONTEND) npm test

check: lint typecheck test ## Everything CI runs before images
