# Quant Terminal – gemensamma kommandon. Kör `make help` för en lista.
.DEFAULT_GOAL := help
SHELL := /bin/bash

BACKEND := backend
FRONTEND := frontend
UV := uv --project $(BACKEND)

.PHONY: help setup setup-nautilus check test fmt backend-check frontend-check dev-backend dev-frontend secrets licenses up down logs ps api-types api-types-check

help: ## Visa alla kommandon
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[33m%-16s\033[0m %s\n", $$1, $$2}'

setup: ## Installera allt för utveckling (backend, frontend, pre-commit)
	cd $(BACKEND) && uv sync
	cd $(FRONTEND) && pnpm install --frozen-lockfile
	$(UV) run pre-commit install

setup-nautilus: ## Installera NautilusTrader lokalt (Linux, eller macOS 26 och senare)
	cd $(BACKEND) && uv sync --extra nautilus

check: backend-check api-types-check frontend-check secrets licenses ## Kör alla kontroller (samma som CI)

backend-check: ## Kodstil, linting, typer och tester för backend
	cd $(BACKEND) && uv run ruff format --check .
	cd $(BACKEND) && uv run ruff check .
	cd $(BACKEND) && uv run mypy
	cd $(BACKEND) && uv run pytest

frontend-check: ## Kodstil, linting, typer, tester och bygge för frontend
	cd $(FRONTEND) && pnpm run format:check
	cd $(FRONTEND) && pnpm run lint
	cd $(FRONTEND) && pnpm run typecheck
	cd $(FRONTEND) && pnpm run test
	cd $(FRONTEND) && pnpm run build

secrets: ## Kontrollera att inga hemligheter finns i repot
	git ls-files -z | xargs -0 $(UV) run detect-secrets-hook --baseline .secrets.baseline

licenses: ## Kontrollera licenser för alla beroenden mot config/licenses.toml
	@mkdir -p .cache
	cd $(BACKEND) && uv run pip-licenses --from=mixed --format=json --ignore-packages quant-terminal > ../.cache/python-licenses.json
	cd $(FRONTEND) && pnpm licenses list --json > ../.cache/node-licenses.json
	$(UV) run python -m quant_terminal.tooling.licenses --policy config/licenses.toml \
		--python .cache/python-licenses.json --node .cache/node-licenses.json $(if $(V),--verbose,)

api-types: ## Generera OpenAPI-schema och TypeScript-typer för frontend
	$(UV) run qt api openapi --output frontend/src/api/openapi.json
	$(UV) run qt api types --output frontend/src/api/schema.ts

api-types-check: ## Kontrollera att frontendens API-typer stämmer med backend
	@mkdir -p .cache
	@$(UV) run qt api openapi --output .cache/openapi.json
	@$(UV) run qt api types --output .cache/schema.ts
	@cmp -s .cache/openapi.json frontend/src/api/openapi.json && cmp -s .cache/schema.ts frontend/src/api/schema.ts \
		|| { echo "API-typerna i frontend stämmer inte med backend. Kör: make api-types"; exit 1; }
	@echo "API-typerna i frontend stämmer med backend."

test: ## Kör bara testerna
	cd $(BACKEND) && uv run pytest
	cd $(FRONTEND) && pnpm run test

fmt: ## Formatera all kod
	cd $(BACKEND) && uv run ruff format . && uv run ruff check --fix .
	cd $(FRONTEND) && pnpm run format

dev-backend: ## Starta backend lokalt på port 8000
	cd $(BACKEND) && uv run uvicorn --factory quant_terminal.api.app:create_app --reload --port 8000

dev-frontend: ## Starta frontend lokalt på port 5173
	cd $(FRONTEND) && pnpm dev

up: ## Starta hela miljön i Docker (Postgres, backend, frontend)
	@test -f .env || { echo "Saknar .env. Kör: cp .env.example .env"; exit 1; }
	GIT_COMMIT=$$(git rev-parse HEAD 2>/dev/null) docker compose up -d --build --wait
	@echo ""
	@echo "  Terminalen:  http://localhost:8080"
	@echo "  API-hälsa:   http://localhost:8080/health"

down: ## Stoppa miljön (data finns kvar)
	docker compose down

logs: ## Visa loggar från alla tjänster
	docker compose logs -f --tail=100

ps: ## Visa status för tjänsterna
	docker compose ps
