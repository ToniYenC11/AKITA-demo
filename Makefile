.PHONY: up down psql ingest eval test
include .env
export

# PyTorch build: gpu or cpu. Override with make ingest EXTRA=cpu
EXTRA ?= gpu

# Extra script flags. Example: make ingest ARGS=--reindex
ARGS ?=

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

test:
	uv run --extra $(EXTRA) pytest tests/ -v