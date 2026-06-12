SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

# Load .env if present so Alembic + cli scripts see DATABASE_URL etc.
ifneq (,$(wildcard .env))
  include .env
  export
endif

PYTHON ?= python3.12
COMPOSE ?= docker compose
COMPOSE_INFRA = $(COMPOSE)
COMPOSE_APP = $(COMPOSE) --profile app

# Prefer the project venv binaries so `make test` etc. work without manual activation.
VENV_BIN := $(CURDIR)/.venv/bin
PYTEST   := $(VENV_BIN)/pytest
RUFF     := $(VENV_BIN)/ruff
MYPY     := $(VENV_BIN)/mypy
ALEMBIC  := $(VENV_BIN)/alembic
UVICORN  := $(VENV_BIN)/uvicorn
CELERY   := $(VENV_BIN)/celery
SHOPSCR  := $(VENV_BIN)/shopscraper

.PHONY: help
help:  ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage: make \033[36m<target>\033[0m\n\nTargets:\n"} \
		/^[a-zA-Z_0-9-]+:.*?##/ { printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 } \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) }' $(MAKEFILE_LIST)

##@ Environment
.PHONY: env
env:  ## Copy .env.example to .env (idempotent — does not overwrite)
	@test -f .env && echo ".env already exists" || (cp .env.example .env && echo "wrote .env")

.PHONY: install
install:  ## Create venv and install dev deps
	$(PYTHON) -m venv .venv
	. .venv/bin/activate && pip install --upgrade pip setuptools wheel && pip install -e ".[dev]"

.PHONY: install-cli
install-cli:  ## Symlink the `shopscraper` wrapper into /opt/homebrew/bin
	@chmod +x scripts/shopscraper
	@ln -sf "$(PWD)/scripts/shopscraper" /opt/homebrew/bin/shopscraper
	@echo "installed: /opt/homebrew/bin/shopscraper -> $(PWD)/scripts/shopscraper"
	@shopscraper --help | head -5

.PHONY: uninstall-cli
uninstall-cli:  ## Remove the symlinked `shopscraper` wrapper
	@rm -f /opt/homebrew/bin/shopscraper
	@echo "removed /opt/homebrew/bin/shopscraper"

##@ Docker
.PHONY: up
up:  ## Start postgres + redis (infrastructure only)
	$(COMPOSE_INFRA) up -d postgres redis

.PHONY: up-app
up-app:  ## Start full stack (postgres, redis, api, worker, beat)
	$(COMPOSE_APP) up -d --build

.PHONY: down
down:  ## Stop all containers
	$(COMPOSE_APP) down

.PHONY: nuke
nuke:  ## Stop all containers AND drop volumes (DESTRUCTIVE)
	$(COMPOSE_APP) down -v

.PHONY: ps
ps:  ## Show container status
	$(COMPOSE_APP) ps

.PHONY: logs
logs:  ## Tail all container logs
	$(COMPOSE_APP) logs -f --tail=100

##@ Database
.PHONY: migrate
migrate:  ## Apply all migrations
	$(ALEMBIC) upgrade head

.PHONY: migrate-down
migrate-down:  ## Roll back one migration
	$(ALEMBIC) downgrade -1

.PHONY: revision
revision:  ## Create a new autogen migration. Usage: make revision m="message"
	@if [ -z "$(m)" ]; then echo "Usage: make revision m=\"description\""; exit 1; fi
	$(ALEMBIC) revision --autogenerate -m "$(m)"

.PHONY: db-shell
db-shell:  ## psql into the postgres container
	$(COMPOSE_INFRA) exec postgres psql -U $${POSTGRES_USER:-appscope} -d $${POSTGRES_DB:-appscope}

##@ API / Worker (local, no docker)
.PHONY: api
api:  ## Run FastAPI locally with reload
	$(UVICORN) apps.api.main:app --reload --host 0.0.0.0 --port 8000

.PHONY: worker
worker:  ## Run Celery worker locally
	$(CELERY) -A apps.scraper.celery_app:celery_app worker --loglevel=INFO --concurrency=2

.PHONY: beat
beat:  ## Run Celery beat locally
	$(CELERY) -A apps.scraper.celery_app:celery_app beat --loglevel=INFO

##@ Pipeline (wired up in later steps)
.PHONY: scrape-catalog
scrape-catalog:  ## Discover + scrape all listing metadata (step 2/3 wires implementation)
	$(PYTHON) -m apps.scraper.cli scrape-catalog

.PHONY: scrape-reviews
scrape-reviews:  ## Scrape reviews for one app: `make scrape-reviews app=loop-returns`
	@if [ -z "$(app)" ]; then echo "Usage: make scrape-reviews app=<app-handle>"; exit 1; fi
	$(PYTHON) -m apps.scraper.cli scrape-reviews $(app)

.PHONY: scrape-tier-1
scrape-tier-1:  ## Tier-1 review crawl (returns + adjacent categories first)
	$(PYTHON) -m apps.scraper.cli scrape-tier-1

.PHONY: analyze
analyze:  ## Full phase-2 run: metrics + tier-1 complaint mining + deepdive
	$(PYTHON) -m apps.analysis.cli run

.PHONY: metrics
metrics:  ## Per-app + category metrics only (no LLM, fast)
	$(PYTHON) -m apps.analysis.cli metrics

.PHONY: returns-deepdive
returns-deepdive:  ## Run the returns-thesis gate (returns_deepdive.csv)
	$(PYTHON) -m apps.analysis.cli returns-deepdive

.PHONY: run-pipeline
run-pipeline:  ## End-to-end: Colima + Postgres + discover + focused crawl + analysis (~20-30 min)
	@chmod +x scripts/run_pipeline.sh
	@scripts/run_pipeline.sh

.PHONY: score
score:  ## Re-score categories from cached metrics (fast, no re-mining)
	$(PYTHON) -m apps.analysis.cli score

.PHONY: prds
prds:  ## Generate top-N PRDs (step 6) — STOPS for human review
	$(PYTHON) -m apps.prdgen.cli generate

.PHONY: list-opportunities
list-opportunities:  ## Dry-run: show top-N selected opportunities without calling the LLM
	$(PYTHON) -m apps.prdgen.cli list-opportunities

##@ Quality
.PHONY: fmt
fmt:  ## Format + autofix with ruff
	$(RUFF) format .
	$(RUFF) check --fix .

.PHONY: lint
lint:  ## Lint with ruff
	$(RUFF) check .

.PHONY: typecheck
typecheck:  ## mypy
	$(MYPY) apps db

.PHONY: test
test:  ## Run tests
	$(PYTEST)

.PHONY: check
check: lint typecheck test  ## Lint + typecheck + test
