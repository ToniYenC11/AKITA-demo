# AKITA demo tasks. Set AKITA_DEVICE=cpu|gpu to force a profile.
PORT ?= 5002
FRONTEND := demo/frontend
# Ollama models for the active profile (the CPU embedder is fastembed, not Ollama).
MODELS = uv run python -c "from demo.backend.device import PROFILE as P; print(P['llm']); P['name'] == 'gpu' and print(P['embedder'])"

.PHONY: help setup install models seed build run dev test lint health profile

help:
	@echo "make setup    install deps, pull models, seed the library, build the UI"
	@echo "make install  uv sync + bun install"
	@echo "make models   ollama pull the models of the active profile"
	@echo "make seed     load data/pdf/ into demo/store/<profile>/ (stop the server first)"
	@echo "make build    build the UI into $(FRONTEND)/dist/"
	@echo "make run      start the app at http://127.0.0.1:$(PORT)/"
	@echo "make dev      start the Vite dev server (run 'make run' with the same PORT first)"
	@echo "make test     backend and frontend tests"
	@echo "make lint     frontend type check"
	@echo "make health   check the running server"
	@echo "make profile  print the active device profile"

setup: install models seed build

install:
	uv sync
	bun install --cwd $(FRONTEND)

models:
	@ollama list >/dev/null 2>&1 || { echo "Ollama does not answer. Run: ollama serve"; exit 1; }
	$(MODELS) | xargs -n1 ollama pull

seed:
	mkdir -p data/pdf  # git ignores data/, so a fresh clone may not have it
	uv run python -m demo.backend.seed

build:
	bun run --cwd $(FRONTEND) build

run:
	uv run uvicorn demo.backend.app:app --port $(PORT)

dev:
	AKITA_PORT=$(PORT) bun run --cwd $(FRONTEND) dev

test:
	uv run --with pytest pytest demo/backend -q
	bun run --cwd $(FRONTEND) test

lint:
	bun run --cwd $(FRONTEND) lint

health:
	@curl -fsS http://127.0.0.1:$(PORT)/api/health && echo

profile:
	@uv run python -c "from demo.backend.device import PROFILE; print(PROFILE['name'])"
