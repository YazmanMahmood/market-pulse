# Market Pulse — developer tasks.
# Windows: run these from Git Bash, or use the equivalent commands in README.md.

SHELL := /bin/bash
COMPOSE := docker compose

.PHONY: help
help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.PHONY: secrets
secrets: ## Print freshly generated secrets to paste into .env
	@python backend/scripts/gen_secrets.py

# Compose loads docker-compose.override.yml automatically, so $(COMPOSE) is
# the development stack. Production is the base file on its own, which is
# what $(COMPOSE_PROD) names.
COMPOSE_PROD := docker compose -f docker-compose.yml

.PHONY: up
up: ## Build and start the whole stack (development)
	$(COMPOSE) up --build -d
	@echo "api  -> http://localhost:8000/docs"
	@echo "web  -> http://localhost:3000"

.PHONY: up-prod
up-prod: ## Build and start the production stack (no reload, no bind mounts)
	$(COMPOSE_PROD) up --build -d

.PHONY: migrate-prod
migrate-prod: ## Apply migrations against the production stack
	$(COMPOSE_PROD) run --rm api alembic upgrade head

.PHONY: down-prod
down-prod: ## Stop the production stack
	$(COMPOSE_PROD) down

.PHONY: down
down: ## Stop the stack (keeps the database volume)
	$(COMPOSE) down

.PHONY: reset
reset: ## Stop the stack and DELETE the database volume
	$(COMPOSE) down -v

.PHONY: logs
logs: ## Tail logs from every service
	$(COMPOSE) logs -f

.PHONY: migrate
migrate: ## Apply database migrations
	$(COMPOSE) run --rm api alembic upgrade head

.PHONY: user
user: ## Create/reset a local login: make user e=admin@marketpulse.pk p=12345678
	$(COMPOSE) run --rm api python scripts/create_user.py "$(e)" "$(p)"

.PHONY: revision
revision: ## Autogenerate a migration: make revision m="add x"
	$(COMPOSE) run --rm api alembic revision --autogenerate -m "$(m)"

.PHONY: test
test: ## Run the backend test suite
	$(COMPOSE) run --rm api pytest -q

.PHONY: test-local
test-local: ## Run only the tests that need no database
	cd backend && pytest -q -m "not needs_db"

.PHONY: lint
lint: ## Ruff + mypy
	cd backend && ruff check . && ruff format --check . && mypy app

.PHONY: fmt
fmt: ## Autoformat
	cd backend && ruff check --fix . && ruff format .

.PHONY: lock
lock: ## Recompile pinned requirements.txt from requirements.in
	cd backend && pip-compile --quiet --strip-extras --output-file=requirements.txt requirements.in
	cd backend && pip-compile --quiet --strip-extras --output-file=requirements-dev.txt requirements-dev.in

.PHONY: audit
audit: ## Dependency vulnerability scan (python + node)
	cd backend && pip-audit -r requirements.txt --strict || true
	cd frontend && npm audit --audit-level=high || true

.PHONY: init-local
init-local: ## Build the local (SQLite) schema and load config-driven rows
	cd backend && .venv/Scripts/python scripts/init_local_db.py

.PHONY: pipeline
pipeline: ## Collect -> indicators -> opportunities -> tag -> consolidate -> match
	cd backend && .venv/Scripts/python scripts/pipeline.py

.PHONY: pipeline-stats
pipeline-stats: ## What is currently stored
	cd backend && .venv/Scripts/python scripts/pipeline.py --stats

.PHONY: ingest
ingest: ## Poll the feeds once
	cd backend && .venv/Scripts/python scripts/ingest.py --once

.PHONY: sources-status
sources-status: ## Per-source collection health
	cd backend && .venv/Scripts/python scripts/ingest.py --status

.PHONY: scheduler
scheduler: ## Run the job scheduler in the foreground
	cd backend && .venv/Scripts/python -m app.scheduler.runner

.PHONY: intelligence
intelligence: ## Run one Groq monitoring pass for every registered business
	cd backend && .venv/Scripts/python scripts/run_intelligence.py

.PHONY: intelligence-demo
intelligence-demo: ## Five hypothetical industries through config generation (writes nothing)
	cd backend && .venv/Scripts/python scripts/intelligence_demo.py

.PHONY: intelligence-demo-full
intelligence-demo-full: ## As above, plus a full monitoring pass against the stored archive
	cd backend && .venv/Scripts/python scripts/intelligence_demo.py --monitor
