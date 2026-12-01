# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo holds

AKITA is an academic paper recommendation and Q&A system over arXiv PDFs.
The repo has two separate tracks.
Do not mix them.

1. **Naive RAG demo** (`demo/`): the working app.
   FastAPI backend, in-memory NumPy vector store, local Ollama LLM, RAIJIN React frontend (Vite, built to `demo/frontend/dist/`).
   The frontend plan and specs are in `docs/demo/`.
   Its full spec is `docs/plan/naive-rag-demo.md` (data flow, HTTP API contract, error codes, prompt rules).
   Read that file before you change the demo.
2. **akita/ pipeline** (`akita/`, `scripts/`, `evaluation/`, `tests/`): the production hybrid RAG.
   Postgres + pgvector, dense + full-text retrieval, RRF, cross-encoder rerank, grounded generation on Ollama. GraphRAG comes later.
   The plan for it is in `docs/plan/0*.md` and `docs/specs/`.

`src/akita/` and `offline_main.py` are the old v1 stubs.
The `akita/` package supersedes them.
Do not build on them.

`api_main.py` + `run_search.sh` are the arXiv downloader (`run_search.sh` calls port 3021 by default).
The downloader keeps the arXiv limit of one request every 3 seconds.
Do not run two `run_search.sh` jobs at the same time.

Deploy hardware is decided (D-18, confirmed by D-20): RTX 3060 12 GB, Ryzen 5 5600, 32 GB RAM, headless Ubuntu 26.04 LTS.
Development stays on the CPU-only dev box.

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

Use `uv` for all Python work (Python >= 3.12).
`torch` is a dependency, so always pass `--extra cpu` (dev box) or `--extra gpu`.
The `Makefile` wraps the commands below (`make help`; `EXTRA=`, `PORT=`, and `AKITA_DEVICE=` apply).
`make dev` passes `PORT` to the Vite proxy as `AKITA_PORT`.

Demo:

```bash
uv sync --extra cpu                                   # install deps
ollama pull llama3.2:3b                               # demo LLM, once
uv run --extra cpu python -m demo.backend.seed        # ingest data/pdf/*.pdf into demo/store/<profile>/
bun install --cwd demo/frontend                       # frontend deps, once
bun run --cwd demo/frontend build                     # build the UI into demo/frontend/dist/
uv run --extra cpu uvicorn demo.backend.app:app --port 5002   # demo app + UI at http://127.0.0.1:5002/
bun run --cwd demo/frontend dev                       # dev UI at http://127.0.0.1:5173/, proxies /api to 5002
bun run --cwd demo/frontend lint                      # tsc --noEmit
bun run --cwd demo/frontend test                      # bun test (src/lib/*.test.ts)
uv run --extra cpu python -m demo.backend.retitle [--apply]   # fix bad stored titles (dry run by default)
uv run --extra cpu pytest demo/backend -q             # demo tests, offline, no Ollama needed

uv run --extra cpu uvicorn api_main:app --port 3021 --reload  # arXiv downloader API
./run_search.sh "diffusion models"                    # download papers through it
```

akita/ pipeline (settings come from `.env`; copy `.env.example`):

```bash
make up                  # start Postgres 17 + pgvector in Docker, create the test database
make ingest EXTRA=cpu    # index PDFs under ./data (ARGS=--reindex to rebuild)
make eval EXTRA=cpu      # retrieval recall harness, evaluation/golden.yaml
make test-akita EXTRA=cpu   # pytest tests/ (skips @slow by default); needs make up
make psql                # open psql in the container
make down
```

Run one test: `uv run --extra cpu pytest tests/test_fusion.py::test_name -v`.
Run slow tests (real models, real PDFs): `uv run --extra cpu pytest -m slow`.
The LLM A/B harness is `evaluation/ab_llm.py` (spec: `docs/specs/llm-ab-test.md`).

The demo library lives in process memory.
Writes take a file lock (`demo/store/<profile>/.lock`) and reload first if another process wrote, so a seed and the server can run at the same time.
Read endpoints call `store.refresh()`, so the server shows papers that a seed added without a restart.

## Device profiles

`demo/backend/device.py` picks one profile at import time.
`AKITA_DEVICE=cpu|gpu` wins; else `nvidia-smi -L` decides.

| Profile | LLM (Ollama) | Embedder | Dims | Store |
|---|---|---|---|---|
| `cpu` | `llama3.2:3b` | fastembed `BAAI/bge-small-en-v1.5` | 384 | `demo/store/cpu/` |
| `gpu` | `qwen3:4b-instruct-2507-q4_K_M` | Ollama `qwen3-embedding:0.6b` | 1024 | `demo/store/gpu/` |

The GPU profile fits 6 GB of VRAM.
Each profile has its own store, because the vectors are not compatible.
Seed each store once with that profile active.
`Store` refuses to load vectors of the wrong size.
Qwen3 queries get an `Instruct: ...\nQuery:` prefix; passages do not.
Tests pin `AKITA_DEVICE=cpu` in `demo/backend/conftest.py`.

## Demo architecture (`demo/backend/`)

- `ingest.py`: PDF bytes to clean chunks with `pypdfium2`.
  It drops the author block before `Abstract`, cuts the reference list, tracks section headings, and splits pages into 1,000-char chunks with 150-char overlap.
  `bad_title()` and `get_title()` hold all title rules.
- `store.py`: `Store` keeps `documents.json`, `chunks.json`, and `vectors.npy` under `demo/store/<profile>/` (git-ignored).
  Writes go through a temp file plus `os.replace`, under a lock.
  Search is brute-force cosine (`vectors @ q`) on unit vectors from the profile embedder.
  `search()` returns the top k documents, so sources never repeat a title.
  Each hit holds `passages`: its chunks that rank above document k+1, best first, within `MAX_PASSAGES` (10) in total.
  `answer.build_messages()` puts all passages of a document under one `[n]`.
  fastembed caches its model in `~/.cache/fastembed` (or `FASTEMBED_CACHE_PATH`), not in `/tmp`, so a reboot does not force a download.
  `embed_passages()` is for chunks and `embed_query()` is for questions.
  `ingest_events()` is a generator of progress events, and `add_document()` drains it.
- `answer.py`: builds numbered `[n]` context, calls Ollama `/api/chat` with streaming, scrubs author names from the token stream, and marks cited sources.
- `app.py`: endpoints `/api/health`, `/api/documents` (GET, POST, POST `/stream`), `/api/documents/{id}/pdf`, `/api/ask`, `/api/ask/stream`.
  `Store.add()` keeps the PDF in `demo/store/<profile>/pdfs/`; `pdf_path()` falls back to `data/pdf/` only on a hash match.
  The streaming endpoints return NDJSON events (`progress` / `token` / `done` / `error`).
  Errors use `{"detail": {"code", "message"}}`.
  The app mounts `demo/frontend/dist/` at `/` last (only if it exists), so `/api` routes win.
- `seed.py`: ingests `data/pdf/` (`.pdf` in any case) through the same path. Only arXiv-ID file names go to the arXiv title request, because one bad ID fails the whole request.
  It reports added, already present, and skipped files with the reason.

Upload sends raw PDF bytes as the request body (`Content-Type: application/pdf`, `?filename=`), not multipart.

## Hard rules for the demo

- No author names anywhere: not in the store, not in API JSON, not in LLM output, not in UI text.
  One approved exception (2026-11-30): `GET /api/documents/{id}/pdf` sends the original PDF, which shows its authors.
  `scrub_authors()` runs on chunks and on the answer stream.
  The arXiv seed reads `entry/title` only, never `entry/author`.
- The frontend renders every server string as a React text node, never `dangerouslySetInnerHTML`, `innerHTML`, or `document.write`.
  PDF titles and snippets are untrusted.
- `demo/` is additive.
  It reads `data/pdf/` and never writes there.

## akita/ architecture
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
