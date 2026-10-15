# AKITA

AKITA is a retrieval-augmented generation (RAG) system for research papers.
The current code covers the offline half of that system.
It reads PDF papers from `data/`, splits them into chunks along their section structure, embeds each chunk, and stores the chunks and vectors in Postgres with pgvector.
The query half (retrieval and a FastAPI service) is not written yet.

## Contents

- [Status](#status)
- [How ingestion works](#how-ingestion-works)
- [Repository layout](#repository-layout)
- [Requirements](#requirements)
- [Setup](#setup)
- [Running the ingest](#running-the-ingest)
- [Database schema](#database-schema)
- [Settings you can change](#settings-you-can-change)
- [Design decisions](#design-decisions)
- [Known issues](#known-issues)
- [Next steps](#next-steps)

## Status

| Part | State |
|---|---|
| PDF discovery | Done (`akita/corpus.py`) |
| PDF parsing with Docling | Done (`akita/ingest.py`) |
| Hierarchical chunking | Done (`akita/chunking.py`) |
| Embedding with BGE-M3 | Done (`akita/embedding.py`) |
| Storage in pgvector | Done, but the setup has open issues (see [Known issues](#known-issues)) |
| Skip of documents that are already indexed | Done (`akita/manifest.py`) |
| Removal of chunks from changed or deleted files | Not done |
| Retrieval and question answering | Not started. `embed_query()` exists, nothing calls it. |
| FastAPI service | Not started. `fastapi` and `uvicorn` are installed only. |
| Tests | None. `pytest` is in the `dev` group. |

## How ingestion works

`scripts/offline_ingest.py` processes one PDF at a time.
For each file, `akita.pipeline.ingest_document()` runs these steps:

1. Hash the file bytes with SHA-256 and keep the first 12 hex characters as the `doc_id` (`ingest.pdf_id`).
2. Look up the `doc_id` in the `ingested_documents` table.
   If it is there and `--reindex` is not set, skip the file.
3. Parse the PDF with Docling into a `DoclingDocument` (`ingest.load_doc`).
   Docling's layout model finds titles, section headings, paragraphs, and tables.
   The formula model converts equations to LaTeX.
   OCR is off.
4. Split the document with Docling's `HybridChunker` (`chunking.build_chunks`).
   The chunker follows the section tree and keeps each chunk within 512 tokens of the BGE-M3 tokenizer.
   Small sibling chunks under the same heading are merged.
5. Clean and filter the chunks:
   - Join words that a line break split with a hyphen.
   - Replace email addresses with `[email redacted]`.
   - Drop chunks under References, Bibliography, or Acknowledgements headings.
   - Drop chunks shorter than 120 characters.
6. Embed each chunk's `embed_text` with `BAAI/bge-m3` (1024 dimensions, normalized).
   `embed_text` is the chunk text with its heading path in front.
7. Write the document row and all its chunk rows in one transaction (`storage.upsert_document`).

If a document produces fewer than 3 chunks, the pipeline logs a warning.
That usually means a scanned PDF, which has no text layer while OCR is off.

A failed file does not stop the run.
The script logs the error, counts the failure, continues with the next file, and exits with code 1 at the end.

## Repository layout

| Path | Contents |
|---|---|
| `akita/corpus.py` | Finds PDF files under the data directory, recursively and in sorted order. |
| `akita/ingest.py` | Builds the Docling converter, hashes PDFs, and parses them. |
| `akita/chunking.py` | Defines the `Chunk` record and turns a parsed document into chunks. |
| `akita/embedding.py` | Loads the embedding model once and embeds chunks and queries. |
| `akita/storage.py` | Writes a document and its chunks to Postgres in one transaction. |
| `akita/manifest.py` | Opens the database connection and checks which documents are already indexed. |
| `akita/pipeline.py` | Runs the steps above for one document. |
| `akita/config.py` | Builds the Postgres connection string from environment variables. |
| `akita/exceptions.py` | Defines `IngestError`. |
| `akita/schema.sql` | Tables and indexes for documents and chunks. |
| `scripts/offline_ingest.py` | Command-line entry point for an ingest run. |
| `docker-compose.yml` | Local Postgres 17 with pgvector. |
| `.env.example` | Template for the environment variables. |
| `data/` | Source PDFs. Git ignores this directory. |
| `main.py` | Placeholder from `uv init`. Not used. |
| `docs/`, `src/` | Empty. |

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)
- Docker with the Compose plugin, for the local database
- About 3 GB of disk space for the Docling and BGE-M3 model downloads
- An NVIDIA GPU is optional.
  The code was tuned for a GPU with 4 GB of VRAM.
  On a CPU, the formula model makes each paper take minutes.

## Setup

### 1. Install the Python dependencies

PyTorch comes from one of two indexes, selected by an extra.
Pick one and use the same extra in every `uv` command afterwards.

```bash
uv sync --extra gpu   # CUDA 12.6 build
uv sync --extra cpu   # CPU build
```

A plain `uv sync` or `uv run` without the extra replaces the PyTorch build with the default one from PyPI.

Check the GPU build:

```bash
uv run --extra gpu python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

The expected output is a version ending in `+cu126`, followed by `True`.
The CUDA 12.6 wheels need NVIDIA driver 525.60.13 or newer.

### 2. Create the environment file

```bash
cp .env.example .env
```

Fill in `HF_TOKEN` with a Hugging Face access token.
The other values work as they are for a local database.

`akita/config.py` reads `AKITA_DSN` first.
If it is not set, it builds the connection string from `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, and `POSTGRES_DB`.
All five are required, and the code has no default values for them.
The tests use `POSTGRES_TEST_DB` in place of `POSTGRES_DB` and never read `AKITA_DSN`.

`docker-compose.yml` reads the same `POSTGRES_PORT` for the host side of the port mapping.
If another PostgreSQL server already uses that port on your machine, select a free port, for example `5011`.

### 3. Start the database

The `volumes` section at the end of `docker-compose.yml` has its entry commented out, and Compose rejects the file with `volumes must be a mapping`.
Change the end of the file to:

```yaml
volumes:
  pgdata:
```

Then start the container:

```bash
docker compose up -d
docker compose ps   # wait for "healthy"
```

### 4. Create the tables

Nothing applies `akita/schema.sql` automatically, and the file does not enable the pgvector extension.
Run both steps by hand, before the first ingest:

```bash
set -a; source .env; set +a
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS vector;"
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < akita/schema.sql
```

The order matters.
See the first item in [Known issues](#known-issues).

## Running the ingest

```bash
uv run --extra gpu scripts/offline_ingest.py
```

| Flag | Effect |
|---|---|
| `--data-root PATH` | Read PDFs from `PATH`. The default is `data/` in the project root. |
| `--dry-run` | Parse and chunk only. Log the first 3 chunks of each file. Nothing is embedded or written. |
| `--reindex` | Process every file again, including files that are already in the database. |

Try `--dry-run` on a new set of papers first.
It shows the heading path and page number of the first chunks, so you can check the section structure before you spend time on embedding.

The run ends with a summary line:

```
Run complete | indexed=9 | skipped=0 | failed=0 | chunks=...
```

A second run over the same files must show `indexed=0` and every file as skipped.

### Out-of-memory errors on the GPU

`akita/ingest.py` already sets every Docling batch size to 1 and turns OCR off.
If the GPU still runs out of memory:

1. Run `nvidia-smi` and stop any of your own processes that hold GPU memory.
2. Run with `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`.
3. Set `DO_FORMULA_ENRICHMENT = False` in `akita/ingest.py` for one run, to confirm that the formula model is the cause.

## Database schema

`ingested_documents` has one row per indexed PDF:

| Column | Type | Meaning |
|---|---|---|
| `doc_id` | `TEXT` | Primary key. Truncated SHA-256 of the file bytes. |
| `filename` | `TEXT` | File name at the time of ingestion. |
| `chunk_count` | `INTEGER` | Number of chunks written. |
| `ingested_at` | `TIMESTAMPTZ` | Time of the last write. |

`chunks` has one row per chunk:

| Column | Type | Meaning |
|---|---|---|
| `chunk_id` | `TEXT` | Primary key, `<doc_id>:<index>`. |
| `doc_id` | `TEXT` | Foreign key to `ingested_documents`, with `ON DELETE CASCADE`. |
| `parent_id` | `TEXT` | `<doc_id>:sec:<hash of heading path>`. All chunks of one section share it. |
| `text` | `TEXT` | Cleaned chunk text, for display and citations. |
| `heading_path` | `TEXT[]` | Section headings from the top of the document down to the chunk. |
| `page_no` | `INTEGER` | First page of the chunk. |
| `embedding` | `vector(1024)` | BGE-M3 vector of `embed_text`. |
| `tsv` | `tsvector` | Generated from `text` for full-text search. |

Indexes: HNSW on `embedding` with cosine distance, GIN on `tsv`, and B-tree on `parent_id`.

`embed_text` is not stored.
Only its vector is.

## Settings you can change

All settings are module constants.

| Constant | File | Default | Notes |
|---|---|---|---|
| `DO_OCR` | `ingest.py` | `False` | Turn on for scanned PDFs. Costs GPU memory and time. |
| `DO_FORMULA_ENRICHMENT` | `ingest.py` | `True` | LaTeX output for equations. The slowest step. |
| `PAGE_BATCH_SIZE`, `LAYOUT_BATCH_SIZE`, `TABLE_BATCH_SIZE` | `ingest.py` | `1` | Raise them on a GPU with more memory. |
| `NUM_THREADS` | `ingest.py` | `4` | CPU threads for Docling. |
| `EMBEDDING_MODEL_ID` | `embedding.py` | `BAAI/bge-m3` | A change here also needs `EMBEDDING_DIM` and the `vector(1024)` column changed, and a full reindex. |
| `MAX_CHUNK_TOKENS` | `embedding.py` | `512` | Chunk size limit, counted with the embedding model's tokenizer. |
| `EMBED_BATCH_SIZE` | `embedding.py` | `32` | Chunks per forward pass. |
| `DROP_SECTIONS` | `chunking.py` | references, bibliography, acknowledgements | Matched against every heading in the path, case-insensitive. |
| `MIN_CHUNK_CHARS` | `chunking.py` | `120` | Shorter chunks are dropped. |
| `MIN_CHUNKS_PER_DOC` | `pipeline.py` | `3` | Below this, the pipeline warns about a possible scanned PDF. |

## Design decisions

Documents are identified by the hash of their bytes, not by their file name.
A renamed file is still skipped, and two copies of the same paper are indexed once.
The drawback is that a re-exported PDF with the same text gets a new ID.

A document and its chunks are written in one transaction.
If the run stops in the middle of a document, nothing for that document is saved, and the next run processes it again.

The chunker counts tokens with the tokenizer of the embedding model.
With a different tokenizer, a chunk could be longer than the model's 512-token window, and the model would cut off the end without an error.

Each chunk is embedded with its heading path in front (`embed_text`), but the stored `text` has no prefix.
A sentence such as "We use 5 folds" is hard to find without "3.2 Evaluation" next to it, while the user should see the original text in a citation.

`parent_id` groups the chunks of one section.
Retrieval can search small chunks and then pass the whole section to the language model.

Author names and citation markers stay in the text.
They are kept for a planned knowledge-graph stage, where they become entities and edges.

OCR is off because every paper in `data/` is a born-digital arXiv PDF with a text layer.

The embedding model loads once per process (`functools.lru_cache`), because it is several hundred megabytes.
The query side must use `embed_query()` from the same module, so that queries and chunks share one vector space.

## Known issues

These were found by reading the code and, where noted, by running it.
None of them is fixed yet.

1. Two different definitions of `ingested_documents` exist.
   `akita/manifest.py` runs its own `CREATE TABLE IF NOT EXISTS` with `ingested_at TEXT NOT NULL` and no default.
   `akita/schema.sql` declares `ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()`.
   If the script runs before `schema.sql` is applied, the manifest version wins, every insert in `storage.upsert_document` fails on the missing `ingested_at`, and the `chunks` table does not exist.
   After that, `schema.sql` also fails, because it uses `CREATE TABLE` without `IF NOT EXISTS`.
2. `docker-compose.yml` does not pass validation (`volumes must be a mapping`).
   Verified with `docker compose config`.
3. `schema.sql` does not run `CREATE EXTENSION vector`, so the `vector(1024)` column fails on a new database.
4. A changed PDF gets a new `doc_id`, and the chunks of the old version stay in the database.
   A deleted PDF also keeps its chunks.
   `IngestManifest.forget()` can delete a document and its chunks, but nothing calls it.
5. `--reindex` overwrites chunks by `chunk_id`, which is a position in the document.
   If the new run produces fewer chunks, the extra old chunks stay.
6. The docstrings in `akita/manifest.py` still describe a SQLite file, and the module imports `sqlite3` without using it.
   The class uses Postgres.
7. `__pycache__/*.pyc` files are committed.
   `.gitignore` does not list `__pycache__/`.
8. `pdf_id` keeps 48 bits of the hash.
   That is safe for a small corpus, but the full digest costs nothing extra.
9. The project description in `pyproject.toml` and the root `README.md` are still empty placeholders.

## Next steps

- Fix the known issues above, starting with the schema conflict, so that a clean checkout can run end to end.
- Delete stale chunks when a file changes or disappears from `data/`.
- Write the retrieval step: embed the question with `embed_query()`, search the HNSW index, optionally combine with the `tsv` full-text index, and expand hits to their section through `parent_id`.
- Add the FastAPI service around retrieval and answer generation.
- Add tests, at least for `chunking._clean`, `chunking._is_dropped`, and the skip logic in `pipeline.ingest_document`.
- Build the knowledge-graph stage from author names and citations.
