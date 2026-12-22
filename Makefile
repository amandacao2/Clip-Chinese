.DEFAULT_GOAL := help
SHELL := /bin/bash

BACKEND := cd backend &&
FRONTEND := cd frontend &&

help: ## Show targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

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

COMPOSE := docker compose
COMPOSE_GPU := docker compose -f compose.yaml -f compose.gpu.yaml

.env:
	./scripts/init-env.sh

up: .env ## Build and start the stack (CPU worker) at http://localhost:8080
	$(COMPOSE) up -d --build --wait api web
	$(COMPOSE) up -d --build worker
	@echo "Open $$(grep ^CLIPZH_PUBLIC_URL= .env | cut -d= -f2-) - demo login: $$(grep ^CLIPZH_DEMO_EMAIL= .env | cut -d= -f2) / $$(grep ^CLIPZH_DEMO_PASSWORD= .env | cut -d= -f2)"

up-gpu: .env ## Same, with the CUDA worker (NVIDIA Container Toolkit required)
	$(COMPOSE_GPU) up -d --build --wait api web
	$(COMPOSE_GPU) up -d --build worker

dev-deps: ## Data stores for local development (localhost ports, dev credentials)
	docker compose -f compose.dev.yaml up -d

down: ## Stop the stack (keeps data volumes)
	$(COMPOSE) down

logs: ## Follow api and worker logs
	$(COMPOSE) logs -f api worker

seed: ## Re-run seeding (reference data, grammar KB, demo account)
	$(COMPOSE) run --rm seed

e2e: ## Playwright end-to-end test against the running stack
	cd frontend && E2E_BASE_URL=$${E2E_BASE_URL:-http://localhost:8080} npx playwright test

evals: ## Evaluation harness (needs Postgres, espeak-ng, tesseract; see backend/evals)
	$(BACKEND) uv run python -m evals.run

.PHONY: help install lint typecheck test check up up-gpu dev-deps down logs seed e2e evals
