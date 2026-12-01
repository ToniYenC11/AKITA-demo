# AKITA tasks: the demo app (demo/) and the akita/ pipeline.
-include .env
export

# Demo: set AKITA_DEVICE=cpu|gpu to force a profile.
PORT ?= 5002
FRONTEND := demo/frontend
# Ollama models for the active profile (the CPU embedder is fastembed, not Ollama).
MODELS = uv run --extra $(EXTRA) python -c "from demo.backend.device import PROFILE as P; print(P['llm']); P['name'] == 'gpu' and print(P['embedder'])"

# PyTorch build: gpu or cpu. Override with make <target> EXTRA=cpu
EXTRA ?= gpu

# Extra script flags. Example: make ingest ARGS=--reindex
ARGS ?=

.PHONY: help setup install models seed build run dev test test-demo test-akita lint health profile \
	up down psql ingest eval

help:
	@echo "Demo (demo/):"
	@echo "make setup       install deps, pull models, seed the library, build the UI"
	@echo "make install     uv sync + bun install"
	@echo "make models      ollama pull the models of the active profile"
	@echo "make seed        load data/pdf/ into demo/store/<profile>/ (stop the server first)"
	@echo "make build       build the UI into $(FRONTEND)/dist/"
	@echo "make run         start the app at http://127.0.0.1:$(PORT)/"
	@echo "make dev         start the Vite dev server (run 'make run' with the same PORT first)"
	@echo "make lint        frontend type check"
	@echo "make health      check the running server"
	@echo "make profile     print the active device profile"
	@echo ""
	@echo "akita/ pipeline:"
	@echo "make up          start Postgres + pgvector and create the test database"
	@echo "make down        stop Postgres"
	@echo "make psql        open psql in the container"
	@echo "make ingest      index PDFs under ./data"
	@echo "make eval        retrieval recall harness"
	@echo ""
	@echo "make test        demo tests and akita tests (akita tests need 'make up')"
	@echo "make test-demo   demo backend and frontend tests"
	@echo "make test-akita  pytest tests/"

setup: install models seed build

install:
	uv sync --extra $(EXTRA)
	bun install --cwd $(FRONTEND)

models:
	@ollama list >/dev/null 2>&1 || { echo "Ollama does not answer. Run: ollama serve"; exit 1; }
	$(MODELS) | xargs -n1 ollama pull

seed:
	mkdir -p data/pdf  # git ignores data/, so a fresh clone may not have it
	uv run --extra $(EXTRA) python -m demo.backend.seed

build:
	bun run --cwd $(FRONTEND) build

run:
	uv run --extra $(EXTRA) uvicorn demo.backend.app:app --port $(PORT)

dev:
	AKITA_PORT=$(PORT) bun run --cwd $(FRONTEND) dev

test: test-demo test-akita

test-demo:
	uv run --extra $(EXTRA) pytest demo/backend -q
	bun run --cwd $(FRONTEND) test

test-akita:
	uv run --extra $(EXTRA) pytest tests/ -v

lint:
	bun run --cwd $(FRONTEND) lint

health:
	@curl -fsS http://127.0.0.1:$(PORT)/api/health && echo

profile:
	@uv run --extra $(EXTRA) python -c "from demo.backend.device import PROFILE; print(PROFILE['name'])"

up:
	docker compose up -d
	@docker compose exec postgres pg_isready -U $(POSTGRES_USER)
	@docker compose exec postgres psql -U $(POSTGRES_USER) -d $(POSTGRES_DB) -tAc "SELECT 1 FROM pg_database WHERE datname='$(POSTGRES_TEST_DB)'" | grep -q 1 \
		|| docker compose exec postgres createdb -U $(POSTGRES_USER) $(POSTGRES_TEST_DB)

down:
	docker compose down

psql:
	docker compose exec postgres psql -U $${POSTGRES_USER} -d $${POSTGRES_DB}

ingest:
	uv run --extra $(EXTRA) python scripts/offline_ingest.py --data-root ./data $(ARGS)

eval:
	uv run --extra $(EXTRA) python evaluation/run_eval.py
