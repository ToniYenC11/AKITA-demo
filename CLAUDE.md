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
2. **AKITA v2 / hybrid RAG** (`src/akita/`, `offline_main.py`, `docs/plan/0*.md`, `docs/specs/`): mostly planned, partly stubbed.
   Target stack: Postgres + pgvector, LangChain, Docling, hybrid dense + lexical search with RRF, later GraphRAG.
   Planning state and open decisions live in `docs/plan/STATE.json` and `docs/plan/03-decisions.md`.

`api_main.py` + `run_search.sh` are the arXiv downloader (`run_search.sh` calls port 3021 by default).
The downloader keeps the arXiv limit of one request every 3 seconds.
Do not run two `run_search.sh` jobs at the same time.

## Commands

Use `uv` for all Python work (Python >= 3.12).

```bash
uv sync                                               # install deps
ollama pull llama3.2:3b                               # demo LLM, once
uv run python -m demo.backend.seed                    # ingest data/pdf/*.pdf into demo/store/<profile>/
bun install --cwd demo/frontend                       # frontend deps, once
bun run --cwd demo/frontend build                     # build the UI into demo/frontend/dist/
uv run uvicorn demo.backend.app:app --port 5002       # demo app + UI at http://127.0.0.1:5002/
bun run --cwd demo/frontend dev                       # dev UI at http://127.0.0.1:5173/, proxies /api to 5002
bun run --cwd demo/frontend lint                      # tsc --noEmit
bun run --cwd demo/frontend test                      # bun test (src/lib/*.test.ts)
uv run python -m demo.backend.retitle [--apply]       # fix bad stored titles (dry run by default)

uv run --with pytest pytest demo/backend -q           # demo tests, offline, no Ollama needed
uv run --with pytest pytest demo/backend/test_demo.py::test_scrub_email -q   # one test

uv run uvicorn api_main:app --port 3021 --reload      # arXiv downloader API
./run_search.sh "diffusion models"                    # download papers through it
```

The `Makefile` wraps these (`make help`; `PORT=` and `AKITA_DEVICE=` apply).
`make dev` passes `PORT` to the Vite proxy as `AKITA_PORT`.

The library lives in process memory.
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
