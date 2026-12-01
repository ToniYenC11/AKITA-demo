# Architecture

Written 2026-09-27 by tech-lead.
Status: PROPOSED where 03-decisions.md says PROPOSED.
The captain holds the architecture gate.
D-1 to D-4 and D-18 are captain decisions and are closed.

## Context

AKITA reads arXiv PDFs that `api_main.py` downloads into `data/pdf/`.
An offline ingest job writes papers and chunks into one PostgreSQL database with pgvector.
A query API takes a question, retrieves chunks with one SQL statement (dense branch plus full-text branch, fused by RRF), reranks them on the CPU, and streams a cited answer from an LLM engine through an OpenAI-compatible endpoint.
The LLM engine is Ollama on the dev box and vLLM (or Ollama) on the deploy PC, which is an RTX 3060 12 GB box (Tier 1, D-18).
Stage 2 (GraphRAG) adds graph tables to the same database and one more ranked list to the same RRF statement.
External services: arXiv API (metadata and PDFs, 1 request per 3 s), Semantic Scholar Graph API (stage 2 citations).

## Components

| Component | The one job | Owner agent | Root path | Stage |
|---|---|---|---|---|
| downloader | Download arXiv PDFs into `data/pdf/` under the arXiv rate limit | coding-backend | `api_main.py` | exists, kept |
| paper-metadata | Write each downloaded paper's arXiv metadata as a `papers` row | coding-backend | `src/akita/ingest/metadata.py` | v1 |
| schema | Define the tables, the generated tsvector column, and the indexes | coding-backend | `src/akita/ingest/init_db.sql` | v1 |
| parse-chunk | Turn one PDF into heading-aware chunks | coding-backend | `src/akita/ingest/parse.py` | v1 |
| index | Embed chunks and upsert them by content hash | coding-backend | `src/akita/ingest/index.py` | v1 |
| hybrid-retriever | Return the RRF-fused top 30 chunks for a query from one SQL statement | coding-backend | `src/akita/retrieve/hybrid.py` | v1 |
| rerank | Keep the 5 chunks the cross-encoder scores highest | coding-backend | `src/akita/retrieve/rerank.py` | v1 |
| answer-chain | Turn a question into a cited answer or a refusal through one LCEL chain | coding-backend | `src/akita/generate/answer.py` | v1 |
| query-api | Serve the answer chain as a streaming POST /query and a GET /health | coding-backend | `src/akita/api.py` | v1 |
| eval | Score retrieval on the golden set and log each run | coding-aiml | `eval/run_eval.py` | v1 |
| graph-build | Write author, citation, entity, and relation rows | coding-backend | `src/akita/graph/` | v2, AWAITING-DESIGN |
| graph-branch | Add a third ranked list to the hybrid-retriever's RRF | coding-backend | `src/akita/retrieve/hybrid.py` | v2, AWAITING-DESIGN |
| recommend | Rank related corpus papers for one paper, with reasons | coding-backend | `src/akita/recommend.py` | v2, AWAITING-DESIGN |

`offline_main.py` stays the ingest entry point.
It calls paper-metadata, then parse-chunk, then index, per paper.
The captain writes every component.
"Owner agent" names the reviewer lane only.

## Boundaries

| From | To | Through what | Who owns the contract |
|---|---|---|---|
| downloader | parse-chunk | PDF files `data/pdf/<arxiv_id>.pdf` (a `/` in old-style IDs becomes `_`) | captain |
| downloader | paper-metadata | Imported helpers from `api_main.py`: `fetch_with_backoff`, `normalize_arxiv_id`, `ATOM_NS`, `ARXIV_SEARCH_API`. No HTTP call to the running downloader. | captain |
| paper-metadata | schema | `papers` rows keyed by `arxiv_id` | captain |
| paper-metadata | index | Ordering: the `papers` row for an arxiv_id exists before any `chunks` row for it (foreign key) | captain |
| parse-chunk | index | `list[Document]`: `page_content` = contextualised chunk text; metadata `arxiv_id`, `chunk_index`, `heading_text` | captain |
| index | schema | `chunks` rows, upsert on `content_sha256` | captain |
| hybrid-retriever | schema | One read-only SQL statement with bound parameters | captain |
| hybrid-retriever | rerank | `list[Document]`, metadata `chunk_id`, `arxiv_id`, `paper_title`, `heading_text`, `rrf_score`, `dense_rank`, `lex_rank` | captain |
| answer-chain | LLM engine | OpenAI-compatible `/v1/chat/completions` through `ChatOpenAI(base_url=...)` | captain |
| query-api | answer-chain | `chain.astream({"question": ...})` | captain |
| eval | hybrid-retriever, rerank | The same objects the API uses, called directly | captain |
| graph-branch (v2) | hybrid-retriever | One more CTE in the same statement, fused by the same RRF. No new retriever class. | captain |

## Data model (v1)

This is the contract.
The captain writes the SQL.

`papers`

| Column | Type | Rule |
|---|---|---|
| arxiv_id | TEXT | PRIMARY KEY, normalised without version suffix |
| title | TEXT | NOT NULL |
| authors | TEXT[] | NOT NULL, in arXiv order |
| abstract | TEXT | NOT NULL |
| published | DATE | NOT NULL |
| updated | DATE | NULL |
| categories | TEXT[] | NOT NULL |
| pdf_sha256 | TEXT | NOT NULL |
| ingested_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

`chunks`

| Column | Type | Rule |
|---|---|---|
| id | BIGSERIAL | PRIMARY KEY |
| arxiv_id | TEXT | NOT NULL REFERENCES papers ON DELETE CASCADE |
| chunk_index | INT | NOT NULL; UNIQUE (arxiv_id, chunk_index) |
| paper_title | TEXT | NOT NULL; a copy of papers.title, because a generated column cannot read another table |
| heading_text | TEXT | NOT NULL DEFAULT ''; heading path joined with " > " at ingest, because array_to_string is STABLE and cannot appear in a generated column (measured, D-4) |
| content | TEXT | NOT NULL; the contextualised chunk text from the loader |
| content_sha256 | TEXT | NOT NULL UNIQUE; SHA-256 of arxiv_id, chunk_index, and content (D-14) |
| embedding | vector(384) | NOT NULL; bge-small-en-v1.5 of paper_title + newline + content |
| tsv | tsvector | GENERATED ALWAYS AS (weights A title, B heading_text, C content, config 'english') STORED |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Indexes: HNSW on `embedding vector_cosine_ops`; GIN on `tsv`.

## Data model (v2 additions, stage 2)

Additive only (C-7).
No v1 column changes.

| Table | Purpose | Key rules |
|---|---|---|
| authors | One row per normalised author name | UNIQUE (name_norm) |
| paper_authors | Paper to author, with position | FK papers ON DELETE CASCADE |
| citations | citing arxiv_id to cited work (Semantic Scholar paperId, arXiv ID if any, title) | FK citing paper ON DELETE CASCADE; cited_arxiv_id NULL when the cited work is outside arXiv |
| entities | Extracted Method, Task, Dataset, Metric | CHECK on type; UNIQUE (type, name_norm); embedding vector(384) of the name |
| chunk_entities | Chunk mentions entity | PRIMARY KEY (chunk_id, entity_id); FK chunks ON DELETE CASCADE |
| relations | entity to entity, typed, with the evidence chunk | FK evidence chunk ON DELETE CASCADE |
| extraction_runs | Which chunk was extracted with which model, prompt hash, and schema version | UNIQUE (chunk_id, model, prompt_sha256); makes extraction idempotent |
| communities, community_members (R-GRAPH-3 only) | Leiden or Louvain output and its LLM summary | Built by a batch job |

## Data flow

### Ingest path (v1)

1. The captain runs `run_search.sh` → `api_main.py` downloads PDFs to `data/pdf/`.
2. `offline_main.py` lists `data/pdf/*.pdf`.
3. paper-metadata takes the flock `/tmp/arxiv_downloader_search.lock`, sends one arXiv `id_list` request per 50 IDs (3 s apart), and upserts `papers` rows.
4. For each paper whose `pdf_sha256` changed or that has no chunks: parse-chunk runs `DoclingLoader(export_type=DOC_CHUNKS, chunker=HybridChunker(tokenizer=bge-small, max_tokens=512))`.
5. index deletes the paper's old chunks, embeds the new ones with fastembed on the CPU, and inserts them in one transaction per paper.
6. Postgres computes `tsv` and updates the HNSW and GIN indexes.
7. The run prints a report: papers ok, papers failed with the reason, chunks written.

### Query path (v1)

1. POST /query with `{"question": "..."}`.
2. hybrid-retriever embeds the question (fastembed, CPU) and runs one statement in one transaction:
   `SET LOCAL hnsw.ef_search = 100`, then a dense CTE (top 50 by cosine distance), a lexical CTE (top 50 by `ts_rank` where `tsv @@ websearch_to_tsquery('english', :q)`), UNION ALL, GROUP BY chunk id, score = sum of 1/(60 + rank), top 30.
3. rerank scores the 30 (question, chunk) pairs with bge-reranker-base on the CPU and keeps 5.
4. answer-chain numbers the 5 chunks [1] to [5] with arXiv ID and heading, fills the prompt from `prompts/answer.md`, and streams from `ChatOpenAI(base_url=<engine>)`.
5. query-api streams the text as chunked `text/plain`, then appends the cited-paper list (arXiv ID and title) built from the labels the answer used.
6. If the model output has no valid label, or the retriever returned 0 chunks, the API sends the fixed refusal text.

### Ingest path (v2, GraphRAG)

1. graph-build writes `authors` and `paper_authors` from `papers.authors` (no LLM).
2. graph-build fetches references from Semantic Scholar per arXiv ID (API key, 1 request per second) and writes `citations` (no LLM).
3. graph-build extracts entities and relations per chunk with `with_structured_output(<Pydantic schema>)` on the extraction model (D-10, D-11), skipping chunks already in `extraction_runs` for the same model and prompt hash.
4. graph-build normalises names (lower case, strip punctuation, alias table) and upserts `entities`, `chunk_entities`, `relations`.
5. graph-build embeds each new entity name with the same bge-small model.
6. Only for R-GRAPH-3: a batch job builds an entity co-occurrence graph from `chunk_entities`, runs community detection in Python, and writes community summaries with the LLM.

### Query path (v2, local search)

1. Link the question to entities: nearest `entities.embedding` to the question embedding (top 10, cosine distance under a threshold set from the eval) plus exact `name_norm` matches on question tokens.
2. Graph CTE: chunks that mention the linked entities, ranked by the number of linked entities they mention, then by best entity similarity.
3. The graph CTE joins the same UNION ALL as a third branch, with the same k = 60 (C-7).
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
Every v1 component runs on Tier 0, and moving up a tier changes config only: `llm.base_url`, `llm.model`, and the engine flags.
The embedder and the reranker run on the CPU at every tier (D-5), so the GPU budget is the LLM alone.
All model sizes and KV costs were measured on 2026-09-27 from the Hugging Face API and each model's `config.json` (D-8).
GiB = 2^30 bytes.
Rows marked [Guessing] are estimates to measure, not measurements.

| Tier | Hardware (assumed, except Tier 1) | Engine | Generation model (options; captain picks) | Extraction model for stage 2 (options) | Role |
|---|---|---|---|---|---|
| 0 CPU dev | This WSL2 box: no GPU, 7 GB RAM, 12 threads | Ollama | Recommended: `llama3.2:3b` (dev only, Q-10). Option: `qwen3:8b` (already pulled, 5.2 GB, tight) | Probe only (G-0): `qwen3:8b` on 20 chunks, with other services stopped | Build, test, eval baseline (retrieval metrics do not depend on the LLM) |
| 1 GPU 12 GB (deploy target, D-18) | RTX 3060 12 GB, Ryzen 5 5600 (6 cores, 12 threads), 32 GB DDR4-3200, 2 TB NVMe | Ollama (1-3 users) or vLLM (more users) | Default kept from decisions.md: `hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4`. Option: `Qwen/Qwen3-8B-AWQ` | Serving 8B model is the quality risk (RK-2); prefer Tier 3 or Q-11 | Serve the MVP |
| 2 GPU 24 GB | e.g. RTX 3090/4090 24 GB, 32 GB RAM | vLLM | Options: Llama-3.1-8B AWQ (many users), `Qwen/Qwen3-14B-AWQ` (stronger, 9 sequences of 8192) | `Qwen/Qwen3-32B-AWQ` offline, 4k context, 1 sequence | Serve, and run extraction overnight |
| 3 HPC cluster | Q-4: assumed SLURM, 40-80 GB GPUs, Apptainer, no services | vLLM inside a batch job | Not a serving tier (non-goal) | `Qwen/Qwen3-32B-AWQ` on one 40 GB GPU, or `hugging-quants/Meta-Llama-3.1-70B-Instruct-AWQ-INT4` on one 80 GB GPU or 2 x 40 GB with tensor parallel 2 | Batch: Docling parse of large corpora, extraction, community summaries |

### vRAM budget per tier (LLM only)

KV cache = (utilisation x card) - weights - activations.
Tokens = KV GiB x 1024 / MiB per token.
`--max-model-len 8192` is mandatory for Llama 3.1 (old plan E4, still valid); Qwen3 defaults to 40,960 and needs the same flag.

| Tier and model | Weights (GiB) | --gpu-memory-utilization | vLLM share (GiB) | Activations and CUDA graphs [Guessing] | KV cache (GiB) | MiB per token | Tokens in KV | Full 8192 sequences |
|---|---|---|---|---|---|---|---|---|
| T1 Llama-3.1-8B AWQ | 5.34 | 0.90 of 12 | 10.8 | 0.8 | 4.66 | 0.125 | 38,170 | 4 |
| T1 Qwen3-8B AWQ | 5.68 | 0.90 of 12 | 10.8 | 0.8 | 4.32 | 0.141 | 31,370 | 3 |
| T1 Qwen3-14B AWQ | 9.29 | 0.90 of 12 | 10.8 | 0.8 | 0.71 | 0.156 | 4,650 | 0 (does not fit) |
| T2 Llama-3.1-8B AWQ | 5.34 | 0.90 of 24 | 21.6 | 0.8 | 15.46 | 0.125 | 126,650 | 15 |
| T2 Qwen3-14B AWQ | 9.29 | 0.90 of 24 | 21.6 | 0.8 | 11.51 | 0.156 | 75,440 | 9 |
| T2 Qwen3-32B AWQ | 18.00 | 0.90 of 24 | 21.6 | 1.0 | 2.60 | 0.25 | 10,650 | 1 |
| T3 Qwen3-32B AWQ | 18.00 | 0.90 of 40 | 36.0 | 1.0 | 17.00 | 0.25 | 69,630 | 8 |
| T3 Llama-3.1-70B AWQ | 37.04 | 0.90 of 80 | 72.0 | 1.5 | 33.46 | 0.3125 | 109,640 | 13 |

The remaining 10% of each card holds the CUDA context and driver.
Nothing else loads on the GPU (D-5), so the old plan's startup-order OOM trap (E3) no longer applies.
Start order stays Postgres → LLM engine → query API, because the API's /health checks both.

### RAM budget, Tier 0 (7 GB), serving mode

| Item | RAM | Source |
|---|---|---|
| OS and WSL overhead | about 1.0 GB | [Guessing] |
| PostgreSQL 16 | about 0.3 GB | [Guessing], small corpus |
| bge-small-en-v1.5 ONNX | 0.13 GB | model file size, old plan |
| bge-reranker-base ONNX fp32 | about 1.1 GB | model file size 1.04 GB, old plan |
| query-api Python process | about 0.5 GB | [Guessing] |
| Ollama llama3.2:3b Q4 plus context | about 2.5 GB | [Guessing]; measure in SL-0 |
| Total | about 5.5 GB of 7 GB | |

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

The GPU holds only the LLM (D-5), so the T1 rows of the vRAM budget table apply without change.
The embedder, the reranker, PostgreSQL, and the query API use the CPU and the 32 GB of RAM.
The Tier 0 items other than the LLM add up to about 3 GB, so RAM is not the limit on this PC.
[Guessing] Docling ingest can run while the PC serves queries; SL-5 measures the peak RSS of both together.
The D-5 rerank estimate (1-3 s for 30 passages) assumed a 6-core CPU, which this PC has; SL-5 measures it again on this CPU.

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
This list says which of their parts no longer bind.

| File | Part | Status | Replaced by |
|---|---|---|---|
| `data/budget-gpu-rag-deployment-guide.md` | Title and premise "RTX 3060 12 GB and Ryzen 5 5600" | The hardware is the deploy target again, now with 32 GB RAM; the other rows for this file stay obsolete | D-18 |
| same | FAISS or ChromaDB, `all-MiniLM-L6-v2`, `TheBloke/Llama-3-8B-Instruct-AWQ`, EXL2, semantic caching, PCIe argument, 30-50 tokens per second | Obsolete (the old plan already corrected most of these) | D-3, D-8, non-goals |
| same | "Students build orchestration with LangChain or LlamaIndex" | LangChain now chosen; LlamaIndex not used | D-1 |
| `data/pure-roaming-gem.md` | A1 (the RTX 3060 is the deploy target) | Valid again | D-18 |
| same | A4 plain Python, no LangChain | Reversed | D-1 |
| same | Part 2 Qdrant hybrid: named vectors, `Qdrant/bm25` sparse vectors, server-side RRF, `query_points` with `Prefetch` and `FusionQuery` | Obsolete | D-3, D-4 |
| same | Part 3 A `qdrant-client`, `fastembed` sparse role, `pydantic-settings` config rewrite | `qdrant-client` obsolete; fastembed kept for dense and rerank only; config stays in `config.yaml` | D-3 |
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
| `CLAUDE.md` | Pipeline line and "known broken state" | Still accurate; add "LangChain, Postgres full-text + pgvector RRF" when the captain next edits it | captain edits |
| `src/akita/ingest/extract.py` | Whole file | Replaced by `parse.py` (spec parse-chunk); delete when parse-chunk lands | parse-chunk |
| `src/akita/ingest/index.py` | `load_data`, `chunk_md`, `init_db` | Delete when parse-chunk lands (design review finding) | parse-chunk, schema |
| `src/akita/ingest/init_db.sql` | pgvector direction | Kept. Its bugs remain until SL-0: `embedding` declared twice, `TIMESTAMPZ`, `VECTOR(1536)` against 384 dimensions, no papers table, no tsv column | spec schema |
| `pyproject.toml` | Package discovery `where = ["."]` | Wrong (code is in `src/`); captain fixes in SL-0 | spec schema notes |
| `api_main.py` | Kept unchanged. Known defect: its docstring says downloads stream to disk, but `run_download` writes `response.content` after buffering the full response. | Kept; defect logged as KD-2 | |

## Learning debt ledger

Every AGENT or BUY item.
The captain writes all code, so the debt is in the services and models AKITA depends on, not in delegated code.

| Item | What was skipped | Why acceptable | Trigger that forces the captain to learn it |
|---|---|---|---|
| Docling layout models (BUY) | How the PDF layout and table models work | Parsing quality is visible in printed chunks | A golden question fails because a table or two-column page parsed wrongly |
| LangChain LCEL internals (BUY) | How Runnables stream and batch | The chain is 5 steps; the retriever and prompt are ours | A streaming bug, or an upgrade that changes a metric (D-1 REVISIT_IF) |
| bge-small and bge-reranker internals (BUY) | Model training and ONNX export | Retrieval metrics measure them end to end | A model swap is proposed |
| LLM engines Ollama and vLLM (BUY) | PagedAttention, quantisation kernels | The old learning guide Phase 7 covers them when SL-5 starts | SL-5 on a GPU tier |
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
