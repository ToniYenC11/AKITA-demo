# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project
AKITA is a RAG question-answering system over arXiv paper PDFs.
- MVP: hybrid retrieval (pgvector dense + Postgres full-text) → RRF fusion → cross-encoder rerank → context assembly → grounded generation.
- Final product: GraphRAG, added as plain Postgres tables and one more RRF branch. It must beat the MVP eval baseline.
- Deploy hardware is decided (D-18): RTX 3060 12 GB, Ryzen 5 5600, 32 GB RAM. Development stays on the CPU-only dev box.

## Plan documents
The plan in `docs/` is the source of truth for the agents, including the GraphRAG work.
- `.claude/PROJECT.json` — project contract for the agents.
- `docs/plan/03-decisions.md` — decision records (append-only).
- `docs/plan/04-build-order.md` — build slices and probes.
- `docs/plan/06-architecture.md` — components, data model, hardware tiers.
- `docs/plan/00-requirements.md` — requirements and open questions.
- `docs/plan/STATE.json`, `docs/plan/experiments.jsonl` — planning state and experiment log.
- `docs/specs/*.md` — one spec per component. `docs/qa/test-plan.json` — QA rows.

The docs were written before the current `akita/` code.
Where docs and code disagree on stack or models, the code is the current state.
Example: the docs name LangChain, fastembed, and bge models; the code uses sentence-transformers, Qwen3 models, and Ollama.
Flag each disagreement to the captain. Do not silently pick one.

`docs/diagrams/` is git-ignored. Diagrams stay local only.

## Commands
Python 3.12, managed with `uv`. Settings come from `.env` (copy `.env.example`).

```bash
make up                  # start Postgres 17 + pgvector in Docker
make ingest              # index PDFs under ./data (EXTRA=cpu on the dev box)
make ingest ARGS=--reindex
make eval                # retrieval recall harness, evaluation/golden.yaml
make test                # pytest tests/ (skips @slow by default)
make psql                # open psql in the container
make down
```

Use `EXTRA=cpu` on the dev box, for example `make test EXTRA=cpu`.
Run one test: `uv run --extra cpu pytest tests/test_fusion.py::test_name -v`.
Run slow tests (real models, real PDFs): `uv run --extra cpu pytest -m slow`.
Tests need Postgres up. `tests/conftest.py` builds a fresh database from `akita/schema.sql` in `POSTGRES_TEST_DB`.
No linter or formatter is set up.

## Architecture
All code is in the `akita/` package. Scripts only parse arguments and loop.

Ingest side (`scripts/offline_ingest.py`):
- `corpus.py` — finds source PDFs in deterministic order.
- `pipeline.py` — one document per transaction: hash, parse, chunk, embed, store, record.
- `ingest.py`, `chunking.py` — Docling parse and hierarchy-aware chunking with metadata.
- `storage.py` — writes documents and chunks.
- `manifest.py` — `ingested_documents` makes re-runs skip done work; `index_metadata` detects an embedder change (`IndexMismatchError`).

Query side (`query.py` composes the stages):
- `retrieval.py` — dense (pgvector) and sparse (`tsvector`) retrievers, tuned for recall.
- `fusion.py` — Reciprocal Rank Fusion on ranks only.
- `reranking.py` — cross-encoder on the fused shortlist.
- `context.py` — parent expansion, dedup, and fit to the prompt budget.
- `generation.py` — Ollama call with explicit `num_ctx` and permission to decline.

Shared:
- `embedding.py` — the only place that loads the embedder. Ingest and query must use the same model.
- `config.py` — DSN (`AKITA_DSN` or `POSTGRES_*`) and generation settings (`OLLAMA_URL`, `GENERATION_MODEL_ID`).
- `schema.sql` — `index_metadata`, `ingested_documents`, `chunks` (`vector(1024)` + generated `tsv`).

Models in code:
- Embedder `Qwen/Qwen3-Embedding-0.6B`, 1024 dims. Changing it needs a schema change and a reindex.
- Reranker `Qwen/Qwen3-Reranker-0.6B`.
- Generator `qwen3:8b` through Ollama (default in `.env.example`).

## Working agreement
The author writes the code in this repo.
Claude plans and reviews unless asked to implement.
