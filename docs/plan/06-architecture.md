# Architecture

Written 2026-09-27 by tech-lead.
Status: PROPOSED where 03-decisions.md says PROPOSED.
The captain holds the architecture gate.
D-1 to D-4 and D-18 are captain decisions and are closed.

## Context

AKITA reads arXiv PDFs that `api_main.py` downloads into `data/pdf/`.
An offline ingest job writes documents and chunks into one PostgreSQL database with pgvector.
A query API takes a question and runs two separate searches (dense and full-text), fuses them by RRF in Python, and reranks them with `Qwen/Qwen3-Reranker-0.6B`.
It then streams a cited answer from Ollama, through Ollama's native `/api/chat` endpoint (D-22).
The LLM engine is Ollama on the dev box and on the deploy PC, which is an RTX 3060 12 GB box (Tier 1, D-18).
Stage 2 (GraphRAG) adds graph tables to the same database and one more ranked list to the same RRF statement.
External services: arXiv API (metadata and PDFs, 1 request per 3 s), Semantic Scholar Graph API (stage 2 citations).

## Components

| Component | The one job | Owner agent | Root path | Stage |
|---|---|---|---|---|
| downloader | Download arXiv PDFs into `data/pdf/` under the arXiv rate limit | coding-backend | `api_main.py` | exists, kept |
| paper-metadata | Write each downloaded paper's arXiv metadata as a `papers` row | coding-backend | `akita/metadata.py` (planned, not built) | v1 |
| schema | Define the tables, the generated tsvector column, and the indexes | coding-backend | `akita/schema.sql` | v1 |
| parse-chunk | Turn one PDF into heading-aware chunks | coding-backend | `akita/ingest.py`, `akita/chunking.py` | v1 |
| index | Embed chunks and upsert them by content hash | coding-backend | `akita/pipeline.py`, `akita/embedding.py`, `akita/storage.py` | v1 |
| hybrid-retriever | Return the RRF-fused top 30 chunks for a query from two searches fused in Python | coding-backend | `akita/retrieval.py`, `akita/fusion.py` | v1 |
| rerank | Keep the 5 chunks the cross-encoder scores highest | coding-backend | `akita/reranking.py` | v1 |
| answer-chain | Turn a question into a cited answer or a refusal through plain function calls to Ollama | coding-backend | `akita/query.py`, `akita/context.py`, `akita/generation.py` | v1 |
| query-api | Serve the answer chain as a streaming POST /query and a GET /health | coding-backend | `akita/api.py` (planned, not built) | v1 |
| eval | Score retrieval on the golden set and log each run | coding-aiml | `evaluation/run_eval.py` | v1 |
| graph-build | Write author, citation, entity, and relation rows | coding-backend | `akita/graph.py` (planned, not built) | v2, AWAITING-DESIGN |
| graph-branch | Add a third ranked list to the hybrid-retriever's RRF | coding-backend | `akita/retrieval.py`, `akita/fusion.py` | v2, AWAITING-DESIGN |
| recommend | Rank related corpus papers for one paper, with reasons | coding-backend | `akita/recommend.py` (planned, not built) | v2, AWAITING-DESIGN |

`scripts/offline_ingest.py` (`make ingest`) is the ingest entry point.
It calls parse-chunk, then index, per PDF. paper-metadata (planned, not built) runs after index.
The captain writes every component.
"Owner agent" names the reviewer lane only.

## Boundaries

| From | To | Through what | Who owns the contract |
|---|---|---|---|
| downloader | parse-chunk | PDF files `data/pdf/<arxiv_id>.pdf` (a `/` in old-style IDs becomes `_`) | captain |
| downloader | paper-metadata | Imported helpers from `api_main.py`: `fetch_with_backoff`, `normalize_arxiv_id`, `ATOM_NS`, `ARXIV_SEARCH_API`. No HTTP call to the running downloader. | captain |
| paper-metadata (planned) | schema | Planned `papers` rows keyed by `arxiv_id`, with `doc_id` referencing `ingested_documents` | captain |
| index | paper-metadata (planned) | Ordering: the `ingested_documents` row for a PDF exists before its `papers` row (foreign key) | captain |
| parse-chunk | index | `Iterator[Chunk]`: `chunk_id`, `doc_id`, `parent_id`, `text`, `embed_text`, `heading_path`, `page_no` | captain |
| index | schema | One `ingested_documents` row and its `chunks` rows per PDF, written in one transaction; skip by `doc_id` | captain |
| hybrid-retriever | schema | Two read-only SQL statements (dense and sparse) with bound parameters | captain |
| hybrid-retriever | rerank | The code passes `list[FusedCandidate]` (`chunk_id`, `text`, `score`, `rank`, `sources`). The spec target element type is open (spec rerank) | captain |
| answer-chain | LLM engine | Ollama `/api/chat` through httpx; `OLLAMA_URL` and `GENERATION_MODEL_ID` from the environment | captain |
| query-api | answer-chain | `answer_stream(question)` (planned) over `answer_question` | captain |
| eval | hybrid-retriever, rerank | The same functions the API uses, called directly | captain |
| graph-branch (v2) | hybrid-retriever | One more ranked list in the same `reciprocal_rank_fusion` call. No new retriever class. | captain |
| client | query-api | Target, not met yet: an authenticated session or token on every route; upload and delete admin-only; rate limit and bounded queue; security headers on every response (SEC-1, SEC-2, SEC-4, SEC-6, SEC-7, SEC-10, SEC-11 in spec query-api) | captain |
| query-api | PostgreSQL | Target, not met yet: PostgreSQL binds 127.0.0.1 with `restart: unless-stopped`; the API uses a least-privilege role, not the superuser (SEC-8) | captain |
| query-api | Ollama | Target: Ollama binds 127.0.0.1 only; `OLLAMA_URL` is localhost (SEC-12, D-25) | captain |
| operator | downloader | Target: `api_main.py` has no authentication, so it never binds a public interface; arXiv over https, `defusedxml`, `%PDF-` and size check before write (SEC-13, SEC-14) | captain |

## Data model (v1)

This is the contract.
The code is the data model (D-27): `akita/schema.sql`.
The captain writes the SQL.

`index_metadata`

| Column | Type | Rule |
|---|---|---|
| key | TEXT | PRIMARY KEY; `embedding_model` and `embedding_dim` |
| value | TEXT | NOT NULL |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

`ingested_documents`

| Column | Type | Rule |
|---|---|---|
| doc_id | TEXT | PRIMARY KEY; SHA-256 of the PDF bytes |
| source_path | TEXT | NOT NULL; UNIQUE; path relative to the corpus root |
| chunk_count | INTEGER | NOT NULL |
| ingested_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

`chunks`

| Column | Type | Rule |
|---|---|---|
| chunk_id | TEXT | PRIMARY KEY; `<doc_id>:<index>`, index zero-padded to 5 digits |
| doc_id | TEXT | NOT NULL REFERENCES ingested_documents ON DELETE CASCADE |
| parent_id | TEXT | NOT NULL; the enclosing section, for parent expansion |
| text | TEXT | NOT NULL; the cleaned chunk text |
| heading_path | TEXT[] | NOT NULL; headings from the document root to the chunk |
| page_no | INTEGER | NULL; first page of the chunk |
| embedding | vector(1024) | NOT NULL; `Qwen/Qwen3-Embedding-0.6B` of the heading-prefixed chunk text, unit length |
| tsv | tsvector | GENERATED ALWAYS AS (to_tsvector('english', text)) STORED |

Indexes: HNSW on `embedding vector_cosine_ops` (m 16, ef_construction 128); GIN on `tsv`; B-tree on `parent_id` and on `doc_id`.

`papers` (planned, not built; spec paper-metadata)

| Column | Type | Rule |
|---|---|---|
| arxiv_id | TEXT | PRIMARY KEY, normalised without version suffix; a planned field only |
| doc_id | TEXT | NOT NULL REFERENCES ingested_documents ON DELETE CASCADE |
| title | TEXT | NOT NULL |
| authors | TEXT[] | NOT NULL, in arXiv order |
| abstract | TEXT | NOT NULL |
| published | DATE | NOT NULL |
| updated | DATE | NULL |
| categories | TEXT[] | NOT NULL |
| ingested_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

## Data model (v2 additions, stage 2)

Additive only (C-7).
No v1 column changes.

| Table | Purpose | Key rules |
|---|---|---|
| authors | One row per normalised author name | UNIQUE (name_norm) |
| paper_authors | Paper to author, with position | FK papers ON DELETE CASCADE |
| citations | citing arxiv_id to cited work (Semantic Scholar paperId, arXiv ID if any, title) | FK citing paper ON DELETE CASCADE; cited_arxiv_id NULL when the cited work is outside arXiv |
| entities | Extracted Method, Task, Dataset, Metric | CHECK on type; UNIQUE (type, name_norm); embedding vector(1024) of the name (`Qwen/Qwen3-Embedding-0.6B`) |
| chunk_entities | Chunk mentions entity | PRIMARY KEY (chunk_id, entity_id); FK chunks ON DELETE CASCADE |
| relations | entity to entity, typed, with the evidence chunk | FK evidence chunk ON DELETE CASCADE |
| extraction_runs | Which chunk was extracted with which model, prompt hash, and schema version | UNIQUE (chunk_id, model, prompt_sha256); makes extraction idempotent |
| communities, community_members (R-GRAPH-3 only) | Leiden or Louvain output and its LLM summary | Built by a batch job |

## Data flow

### Ingest path (v1)

1. The captain runs `run_search.sh` → `api_main.py` downloads PDFs to `data/pdf/`.
2. `scripts/offline_ingest.py` (`make ingest`) walks `--data-root ./data` recursively (`corpus.iter_pdfs`), in sorted path order.
3. It stops with exit code 2 if `index_metadata` names another embedder, unless `--reindex` is given.
4. For each PDF whose `doc_id` (SHA-256 of the bytes) is not in `ingested_documents`: parse-chunk parses it with Docling and chunks it with `HybridChunker` (tokenizer of `Qwen/Qwen3-Embedding-0.6B`, 512 tokens).
5. index embeds the chunks with sentence-transformers `Qwen/Qwen3-Embedding-0.6B` (GPU on Tier 1, CPU on Tier 0), then deletes the document's old chunks and inserts the new ones in one transaction per document.
6. Postgres computes `tsv` and updates the HNSW and GIN indexes.
7. The run prunes documents whose file is gone, writes `index_metadata` after a clean run, and logs the totals: processed, skipped, failed, chunks.
8. paper-metadata (planned, not built) takes the flock `/tmp/arxiv_downloader_search.lock`, sends one arXiv `id_list` request per 50 IDs (3 s apart), and upserts `papers` rows.

### Query path (v1)

1. POST /query with `{"question": "..."}`.
2. hybrid-retriever embeds the question with `Qwen/Qwen3-Embedding-0.6B` and runs two separate searches:
   dense (transaction-local `hnsw.ef_search` 200, top 100 by cosine distance) and sparse (top 100 by `ts_rank_cd` where `tsv @@ websearch_to_tsquery('english', :q)`).
   `reciprocal_rank_fusion` in Python scores each chunk as the sum of 1/(60 + rank) and keeps the top 30 (D-23).
3. rerank scores the 30 (question, chunk) pairs with `Qwen/Qwen3-Reranker-0.6B` (GPU on Tier 1, batch 4) and keeps 5.
4. answer-chain expands the 5 chunks to their sections within 4600 tokens, numbers them [1] to [5] with source and heading, builds the prompt from `SYSTEM_PROMPT`, and calls Ollama `/api/chat` (`num_ctx` 6656, `num_predict` 384).
   The code still holds the old values (`retrieve_k` 50, `ef_search` 100, `fuse_k` 50, `context_k` 5, `max_context_tokens` 8000, `num_ctx` 10240, `num_predict` none, rerank batch 16, timeout 180 s).
   The author must apply D-23.
5. query-api streams the text as chunked `text/plain`, then appends the cited-paper list (arXiv ID and title) built from the labels the answer used.
6. If the model output has no valid label, or the retriever returned 0 chunks, the API sends the fixed refusal text.

### Ingest path (v2, GraphRAG)

1. graph-build writes `authors` and `paper_authors` from `papers.authors` (no LLM).
2. graph-build fetches references from Semantic Scholar per arXiv ID (API key, 1 request per second) and writes `citations` (no LLM).
3. graph-build extracts entities and relations per chunk with `with_structured_output(<Pydantic schema>)` on the extraction model (D-10, D-11), skipping chunks already in `extraction_runs` for the same model and prompt hash.
4. graph-build normalises names (lower case, strip punctuation, alias table) and upserts `entities`, `chunk_entities`, `relations`.
5. graph-build embeds each new entity name with the same `Qwen/Qwen3-Embedding-0.6B` model.
6. Only for R-GRAPH-3: a batch job builds an entity co-occurrence graph from `chunk_entities`, runs community detection in Python, and writes community summaries with the LLM.

### Query path (v2, local search)

1. Link the question to entities: nearest `entities.embedding` to the question embedding (top 10, cosine distance under a threshold set from the eval) plus exact `name_norm` matches on question tokens.
2. Graph CTE: chunks that mention the linked entities, ranked by the number of linked entities they mention, then by best entity similarity.
3. The graph search adds a third ranked list to the same `reciprocal_rank_fusion` call, with the same k = 60 (C-7).
4. Rerank and generation stay unchanged.
5. For each cited paper, the answer adds its related corpus papers (shared entities, shared references, citations) as "see also".

### Query path (v2, global search, R-GRAPH-3 only)

Map: ask the LLM to answer from each relevant community summary.
Reduce: merge the partial answers into one answer with the communities as sources.
This follows the Microsoft GraphRAG global-search pattern (verified via Context7 /microsoft/graphrag, 2026-09-27) without adopting its pipeline.

## Hardware tiers

The deploy target is Tier 1 (D-18, 2026-10-13).
Q-3 to Q-7 are still open.
Tiers 2 and 3 stay in the table as upgrade and batch options.
Every v1 component runs on Tier 0, and moving up a tier changes config only: `OLLAMA_URL`, `GENERATION_MODEL_ID`, the `uv` extra (`cpu` or `gpu`), and the Ollama server settings.
On Tier 1 the embedder and the reranker share the GPU with the LLM (D-19).
The shared VRAM budget is in D-23.
On Tier 0 the embedder and the reranker run on the CPU in float32.
All model sizes and KV costs were measured on 2026-09-27 from the Hugging Face API and each model's `config.json` (D-8).
GiB = 2^30 bytes.
Rows marked [Guessing] are estimates to measure, not measurements.

| Tier | Hardware (assumed, except Tier 1) | Engine | Generation model (options; captain picks) | Extraction model for stage 2 (options) | Role |
|---|---|---|---|---|---|
| 0 CPU dev | This WSL2 box: no GPU, 7 GB RAM, 12 threads | Ollama | `qwen3:4b-instruct` (D-21; set the full tag `qwen3:4b-instruct-2507-q4_K_M`) | Probe only (G-0): `qwen3:8b` on 20 chunks, with other services stopped | Build, test, eval baseline (retrieval metrics do not depend on the LLM) |
| 1 GPU 12 GB (deploy target, D-18) | RTX 3060 12 GB, Ryzen 5 5600 (6 cores, 12 threads), 32 GB DDR4-3200, 2 TB NVMe | Ollama (D-22) | `qwen3:8b` (D-19); the challenger `qwen3.5:9b` replaces it only if it passes the A/B test | Serving 8B model is the quality risk (RK-2); prefer Tier 3 or Q-11 | Serve the MVP |
| 2 GPU 24 GB | e.g. RTX 3090/4090 24 GB, 32 GB RAM | Ollama (D-22) | `qwen3:8b`, or `qwen3:14b` (Q4_K_M, 9.3 GB, D-24) | `qwen3:14b` offline (D-24) | Serve, and run extraction overnight |
| 3 HPC cluster | Q-4: assumed SLURM, 40-80 GB GPUs, Apptainer, no services | Ollama inside a batch job | Not a serving tier (non-goal) | `qwen3:14b` (D-24); a larger Qwen3 tag only after G-0 shows the need | Batch: Docling parse of large corpora, extraction, community summaries |

### vRAM budget, Tier 1 (Ollama, one shared card)

The old vLLM table is removed (D-22, D-28).
The values come from D-23, with the KV cache in q8_0 (D-28).
All values are estimates until SL-5 measures them.
KV GiB = num_ctx x 0.0703 / 1024 at q8_0, or x 0.1406 / 1024 at f16 (Qwen3-8B: 36 layers x 8 KV heads x 128 dims).

| Item | GiB at q8_0 (default) | GiB at f16 (only after a measurement shows room) |
|---|---|---|
| Fixed: Ollama context 0.3 + `qwen3:8b` weights 4.84 + compute 0.6 + akita context 0.4 + embedder 1.21 + reranker weights 1.11 | 8.46 | 8.46 |
| KV cache at `num_ctx` 6656 | 0.46 | 0.91 |
| Rerank activations at batch 4 (worst case 0.249 per pair) | 1.00 | 1.00 |
| Total | 9.92 of about 11.7 usable | 10.37 of about 11.7 usable |
| Free (C2 needs at least 1.0) | 1.78 | 1.33 |

Tiers 2 and 3 have no budget yet.
Compute one with D-23 FORMULAS when a tier is chosen.

On Tier 1 the embedder and the reranker also load on the GPU (D-19).
Ollama allocates only what its model needs, so the start order does not cause the old plan's OOM trap (E3) (D-22).
Start order stays Postgres → LLM engine → query API, because the API's /health checks both.

### RAM budget, Tier 0 (7 GB), serving mode

| Item | RAM | Source |
|---|---|---|
| OS and WSL overhead | about 1.0 GB | [Guessing] |
| PostgreSQL 16 | about 0.3 GB | [Guessing], small corpus |
| `Qwen/Qwen3-Embedding-0.6B` float32 (sentence-transformers) | about 2.4 GB | estimate, D-21 |
| `Qwen/Qwen3-Reranker-0.6B` float32 (sentence-transformers CrossEncoder) | about 2.4 GB | estimate, D-21 |
| query-api Python process | about 0.5 GB | [Guessing] |
| Ollama `qwen3:4b-instruct` Q4_K_M plus context | about 2.5 GB plus the KV cache | model file 2.5 GB (D-21); measure in SL-0 |
| Total | about 9.1 GB of 7 GB: it does not fit | D-21: run ingest with Ollama stopped, and use a smaller num_ctx on Tier 0 |

Docling ingest pulls torch and layout models.
Run ingest with the query API and Ollama stopped.
SL-0 records its peak RSS (AS-1).

### Deploy PC, Tier 1 (D-18)

| Part | Value |
|---|---|
| CPU | AMD Ryzen 5 5600, 6 cores, 12 threads |
| GPU | NVIDIA RTX 3060 12 GB |
| Motherboard | B550M DS3H |
| RAM | 32 GB DDR4-3200 (2 x 16 GB) |
| Storage | Lexar NM790 2 TB M.2 NVMe Gen 4 |
| PSU | MSI MAG A650GL 650 W 80+ Gold |

The GPU holds the LLM, the embedder, and the reranker (D-19).
The VRAM budget and the rerank batch size are in D-23.
PostgreSQL and the query API use the CPU and the 32 GB of RAM, so RAM is not the limit on this PC.
[Guessing] Docling ingest can run while the PC serves queries; SL-5 measures the peak RSS of both together.
D-23 estimates the rerank time on the GPU (0.067 s per pair at batch 4, slow end); SL-5 measures it.

### Hardware questions for the captain

Q-1 and Q-2 are resolved (D-18).
See Q-3 to Q-7 in 00-requirements.md.

## Walking skeleton

The thinnest path that touches every layer: PDF → chunk → Postgres → dense retrieval → LLM → HTTP → a person who is not the captain.
It has no lexical branch, no reranker, no eval, and one to five papers.

```
DONE_WHEN:   A named person other than the captain opens the tunnel URL on their own device (not on the captain's network),
             sends one question to POST /query about one of 5 ingested papers,
             and receives an answer that contains at least one arXiv ID from those 5 papers.
             GET /health on the same URL returns the database and LLM engine status.
URL:         A temporary Cloudflare quick tunnel (https://<random>.trycloudflare.com) to the dev box, open only during the demo.
             Verified 2026-09-27 on the Cloudflare docs: quick tunnels need no account, allow 200 in-flight requests, have no uptime guarantee, and do NOT support Server-Sent Events.
             So /query streams chunked text/plain, not SSE (D-17).
             Whether chunked text streams through a quick tunnel is [Guessing]; SL-0 tests it. Fallback: a named tunnel on a free Cloudflare account, or an in-person demo on the same LAN.
SESSION 1:   Before any ingest code: GET /health (static "ok") is reachable through the tunnel from a phone on mobile data.
```

## Decision records

The full records are in `docs/plan/03-decisions.md`.
Summary:

| ID | Decision | Status | Door |
|---|---|---|---|
| D-1 | LangChain orchestrates; fits at the loader, retriever interface, prompt, model client, and LCEL chain | ACCEPTED | two-way |
| D-2 | Hybrid RAG is the MVP; GraphRAG is the final stage and must beat the baseline | ACCEPTED | two-way |
| D-3 | PostgreSQL + pgvector replaces Qdrant | ACCEPTED | one-way |
| D-4 | 'english' tsvector (generated, GIN) + websearch_to_tsquery + ts_rank; pgvector HNSW with ef_search 100; depth 50 per branch; RRF k = 60 in one SQL statement with UNION ALL; top 30; custom BaseRetriever | ACCEPTED | two-way |
| D-5 | Embedder and reranker on the CPU at every tier | PROPOSED | two-way |
| D-6 | Reranker is a RunnableLambda over fastembed | PROPOSED | two-way |
| D-7 | One ChatOpenAI(base_url) client for Ollama and vLLM | PROPOSED | two-way |
| D-8 | Models per tier; decisions.md trio kept at Tier 1; Tier 0 needs a dev model | PROPOSED | two-way (LLM), one-way (embedder) |
| D-9 | Stage 2 graph in plain Postgres tables | PROPOSED | one-way-ish |
| D-10 | Extraction via with_structured_output + Pydantic, closed type list | PROPOSED | two-way |
| D-11 | Extraction offline on the largest hardware | PROPOSED | two-way |
| D-12 | Metadata from arXiv id_list; citations from Semantic Scholar | PROPOSED | two-way |
| D-13 | Local search first; global search waits for its trigger | PROPOSED | two-way |
| D-14 | Chunk identity by content hash; additive schema | PROPOSED | one-way |
| D-15 | No LLM-generated SQL or Cypher | PROPOSED | two-way |
| D-16 | CORRECTION: the Llama 3.1 AWQ repository is not gated today | CORRECTION | n/a |
| D-17 | /query streams chunked text/plain, not SSE | PROPOSED | two-way |
| D-18 | Deploy target is Tier 1: RTX 3060 12 GB, Ryzen 5 5600, 32 GB RAM | ACCEPTED | one-way after purchase |
| D-19 | Tier 1 models: Qwen3-Embedding-0.6B, Qwen3-Reranker-0.6B, `qwen3:8b` on Ollama | ACCEPTED | one-way (embedder after SL-2), two-way (others) |
| D-20 | Deploy GPU confirmed as RTX 3060 12 GB; full parts list; headless Ubuntu 26.04 LTS Server | ACCEPTED | one-way after purchase |
| D-21 | Tier 0 dev LLM: `qwen3:4b-instruct` on Ollama | ACCEPTED | two-way |
| D-22 | Ollama is the LLM engine on every tier; Tier 1 server settings (KV cache q8_0) | ACCEPTED | two-way |
| D-23 | Query parameters at their maximum for the RTX 3060 under C1-C3 | ACCEPTED | two-way |
| D-24 | Stage 2 extraction: `qwen3:14b` on the deploy server, one night at a time | ACCEPTED | two-way |
| D-25 | Deploy host setup on headless Ubuntu 26.04 LTS Server; Secure Boot stays on | ACCEPTED | two-way |
| D-26 | One fixed refusal sentence, in the prompt and in the code | ACCEPTED | two-way |
| D-27 | Docs follow the code: Ollama `/api/chat`, D-23 values, rerank target signature, Qwen models, code data model, recursive corpus walk | ACCEPTED | two-way |
| D-28 | KV cache q8_0 first; papers after index; rerank types and `rerank_batch_size`; old plan files to Ollama and Qwen3 | ACCEPTED | two-way |
| D-29 | Golden set is `evaluation/golden.yaml`; `llm-ab-test` component; production accepts admin uploads | ACCEPTED | two-way |

### D-17 — /query streams chunked text/plain

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     POST /query returns a FastAPI StreamingResponse with media type text/plain; charset=utf-8. The answer text streams first; a final block lists the cited papers.
OPTIONS:      (a) Chunked text/plain. (b) Server-Sent Events (text/event-stream), as the old plan and the old guide said.
CHOSEN:       (a). Cloudflare quick tunnels do not support SSE (verified on the Cloudflare docs, 2026-09-27), and `curl -N` reads (a) with no client code.
COST:         No event types, so the client cannot tell the answer from the source list except by a fixed separator line. Browser EventSource cannot consume it.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
REVISIT_IF:   A browser front end is built (then SSE behind a named tunnel or a real host).
```

## Rejected alternatives

Historical record.
These rows keep the names that were rejected, so they still name LangChain, vLLM, and fastembed.

| Alternative | Why rejected | What would change our mind |
|---|---|---|
| Qdrant (old plan) | Captain decision D-3 | n/a |
| PGVectorStore hybrid search | Two queries and a Python fusion; owns the table layout (D-4) | The captain wants LangChain to own the table |
| ParadeDB pg_search, VectorChord-bm25 | New extension before a baseline shows the need (D-4) | D-4 REVISIT_IF (2) |
| EnsembleRetriever + BM25Retriever | In-memory index outside the database, rebuilt at each start | never for this project |
| Neo4j for the graph | Second database; D-9 | Paths of 3 or more hops needed |
| Apache AGE | Extension build, agtype, awkward joins with chunks; D-9 | Cypher becomes a learning goal of its own |
| Microsoft GraphRAG pipeline | Not LangChain; parquet outputs; heavy per-chunk LLM calls; tuned for large hosted models | Q-11 answered yes and the captain wants global search first |
| GraphCypherQAChain / text-to-SQL | Arbitrary-query risk and wrong queries from small models (D-15) | never with a sub-70B model |
| fastembed-gpu on the LLM card | Startup-order OOM trap (E3); D-5 | Rerank p95 above 2 s |
| SSE streaming | Quick tunnels do not support SSE (D-17) | A browser client |

## Obsolete files and decisions

The old files stay unchanged (the captain's rule).
Historical record: the rows keep the old names on purpose.
This list says which of their parts no longer bind.

| File | Part | Status | Replaced by |
|---|---|---|---|
| `data/budget-gpu-rag-deployment-guide.md` | Title and premise "RTX 3060 12 GB and Ryzen 5 5600" | The hardware is the deploy target again, now with 32 GB RAM; the other rows for this file stay obsolete | D-18 |
| same | FAISS or ChromaDB, `all-MiniLM-L6-v2`, `TheBloke/Llama-3-8B-Instruct-AWQ`, EXL2, semantic caching, PCIe argument, 30-50 tokens per second | Obsolete (the old plan already corrected most of these) | D-3, D-8, non-goals |
| same | "Students build orchestration with LangChain or LlamaIndex" | LangChain now chosen; LlamaIndex not used | D-1 |
| `data/pure-roaming-gem.md` | A1 (the RTX 3060 is the deploy target) | Valid again | D-18 |
| same | A4 plain Python, no LangChain | Reversed | D-1 |
| same | Part 2 Qdrant hybrid: named vectors, `Qdrant/bm25` sparse vectors, server-side RRF, `query_points` with `Prefetch` and `FusionQuery` | Obsolete | D-3, D-4 |
| same | Part 3 A `qdrant-client`, `fastembed` sparse role, `pydantic-settings` config rewrite | `qdrant-client` obsolete; fastembed kept for dense and rerank only; config comes from the environment through `akita/config.py` (the old YAML config file is deleted) | D-3 |
| same | Part 3 C Qdrant in Docker, `QdrantClient(path=...)` | Obsolete | D-3 |
| same | Optional group `gpu = fastembed-gpu` | Not needed | D-5 |
| same | E3 and the "Startup order (hard requirement)" with Qdrant first and the embedder on the GPU | Obsolete; new order Postgres → LLM engine → API, nothing but the LLM on the GPU | D-5 |
| same | E5 licence gate and `huggingface-cli login` | Corrected | D-16 |
| same | Corrected vRAM budget (10.67 of 12 GB) | Obsolete | vRAM budget table |
| same | Verification step 3 (Qdrant BM25 branch) and step 7 (Qdrant, vLLM, API order) | Obsolete | QA rows A-5 to A-8, S-13, A-14 |
| same | Files table rows `retrieve/hybrid.py` (Qdrant), `deploy/*.service`, `main.py`, `api.py` | Replaced | Components table |
| same | Still valid: E1, E2, E4, W1, W2, W3, the two-environment rule for vLLM, Ollama for 1-3 users, vLLM for more, ranx, "change one thing then measure" | Kept | |
| `data/learning_guide.md` | Phase 1 and 3 Qdrant instructions (`QdrantClient(path=...)`, Prefetch + FusionQuery) | Obsolete | SL-0, SL-1 |
| same | "What not to study yet": GraphRAG and LangChain rows | Reversed | D-1, D-2 |
| same | Phase 7 as RTX 3060 serving | Replaced by SL-5 on Tier 1 (D-18) | 04-build-order.md |
| same | Timeline table (27 sessions) | Replaced | 04-build-order.md |
| same | Still valid: the depth rule, two gates per phase (code gate and knowledge gate at 80%), evaluation before reranking, never cut ingestion or evaluation, the three traps | Kept | 04-build-order.md reuses them |
| `decisions.md` | The three model names | Kept as Tier 1 defaults | D-8 |
| `README.md` | Frameworks list names LlamaIndex; default port 8080 | LlamaIndex unused; port wrong (5001 per run_search.sh) | captain edits |
| `CLAUDE.md` | akita/ pipeline description | Accurate: it names Postgres + pgvector, RRF, the Qwen3 models, and Ollama | none |
| v1 stubs under the old `src/` package: `ingest/extract.py`, `ingest/index.py`, `ingest/init_db.sql` | Whole files | Deleted in commit `0afea23` | `akita/ingest.py`, `akita/chunking.py`, `akita/pipeline.py`, `akita/schema.sql` |
| `pyproject.toml` | Package discovery `where = ["."]` | Wrong (code is in `src/`); captain fixes in SL-0 | spec schema notes |
| `api_main.py` | Kept unchanged. Known defect: its docstring says downloads stream to disk, but `run_download` writes `response.content` after buffering the full response. | Kept; defect logged as KD-2 | |

## Learning debt ledger

Every AGENT or BUY item.
The captain writes all code, so the debt is in the services and models AKITA depends on, not in delegated code.

| Item | What was skipped | Why acceptable | Trigger that forces the captain to learn it |
|---|---|---|---|
| Docling layout models (BUY) | How the PDF layout and table models work | Parsing quality is visible in printed chunks | A golden question fails because a table or two-column page parsed wrongly |
| Ollama `/api/chat` streaming (BUY) | How the runner batches, schedules, and streams NDJSON | The pipeline is plain function calls; the prompt and the citation check are ours | A streaming bug, or an Ollama upgrade that changes a metric (RK-8) |
| Qwen3-Embedding and Qwen3-Reranker internals (BUY) | Model training and the CrossEncoder yes/no logit head | Retrieval metrics measure them end to end | A model swap is proposed |
| Ollama runner (BUY) | llama.cpp kernels, GGUF quantisation, KV cache types | The old learning guide Phase 7 covers them when SL-5 starts | SL-5 on a GPU tier |
| ranx metric implementations (BUY) | Metric code | Knowledge gate requires stating what each metric hides | Before SL-2 closes (knowledge gate) |
| arXiv and Semantic Scholar APIs (BUY) | Data provenance and coverage | Coverage is reported per run | Semantic Scholar resolves under 70% (D-12) |
| Community detection (BUY, v2) | Leiden and Louvain algorithms | Only needed for R-GRAPH-3 | R-GRAPH-3 promotion |

## Design review record

`design-reviewer` reviewed the component map `akita-arch-v2` on 2026-09-27 before any spec was written.
Verdict: Adjust (no blocking findings).
Applied in this document:

1. Added the boundary downloader → paper-metadata (imported helpers, no HTTP call).
2. Added the ordering boundary paper-metadata → index (papers row before chunks rows).
3. Listed the deletion of `load_data`, `chunk_md`, `init_db` from `index.py` in the obsolete table and in the parse-chunk spec.
4. Stage 2 note: the graph branch goes in as its own named CTE, still one statement (spec hybrid-retriever, notes).
