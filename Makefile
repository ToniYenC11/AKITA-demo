.PHONY: up down psql ingest eval test
include .env
export

up:
	docker compose up -d
	@docker compose exec postgres pg_isready -U $(POSTGRES_USER)

down:
	docker compose down

psql:
	docker compose exec postgres psql -U $${POSTGRES_USER} -d $${POSTGRES_DB}

ingest:
	uv run python scripts/offline_ingest.py --data-root ./data

eval:
	uv run python evaluation/run_eval.py

test:
	uv run pytest tests/ -v