# Decision log

Append only.
Never edit a closed record. Add a new record that supersedes it.
STATUS values: ACCEPTED (the captain decided), PROPOSED (tech-lead recommends; the captain must accept or reject), CORRECTION (a fact the tools forced; no preference involved).
A PROPOSED record binds nothing until the captain marks it ACCEPTED.
The architecture gate is the captain's.

Records D-1 to D-4 are captain decisions from 2026-09-27.
Records D-5 onward are tech-lead proposals from the same day.

---

### D-1 — LangChain orchestrates the pipeline

```
STATUS:       ACCEPTED (captain, 2026-09-27)
DECISION:     Use LangChain for orchestration. This reverses "plain Python, no framework" (pure-roaming-gem.md A4, learning_guide "what not to study yet").
OPTIONS:      Plain Python with thin libraries (old plan); LlamaIndex; LangChain.
CHOSEN:       LangChain. Captain decision.
COST:         A framework hides mechanism, which was the old plan's reason to avoid it.
              Mitigation: the two load-bearing parts (the RRF SQL and the prompt) stay as plain code that the captain writes and can read line by line (D-4, D-7).
              LangChain moves fast; pin exact versions in uv.lock and re-run the eval after every upgrade.
DOOR:         two-way at the edges (loaders, chat model client), one-way nowhere, because the retriever and the chain are thin.
CLASS:        HAND
VERIFIED:     2026-09-27, Context7: langchain-docling DoclingLoader (ExportType.DOC_CHUNKS, chunker=HybridChunker); langchain-openai ChatOpenAI(base_url=...) for vLLM and Ollama /v1; langchain_core.retrievers.BaseRetriever with _get_relevant_documents(query, *, run_manager).
REVISIT_IF:   A LangChain upgrade changes a retrieval metric by more than 0.01 with no code change of ours.
```

Where LangChain fits and where it does not:

| Stage | LangChain? | What |
|---|---|---|
| arXiv download | No | `api_main.py` stays as it is. It works and has the rate limiter. |
| arXiv metadata | No | One HTTP call per batch of IDs. A loader adds nothing. |
| Parse and chunk | Yes | `langchain_docling.DoclingLoader` with `ExportType.DOC_CHUNKS` and `HybridChunker` returns `Document` objects. |
| Embed | No | `fastembed.TextEmbedding` called directly. The custom retriever does not need a LangChain `Embeddings` wrapper. |
| Store and schema | No | Plain SQL in `init_db.sql`. `PGVectorStore` owns its own table layout and fuses in Python (D-4). |
| Hybrid retrieval | Yes, as the interface only | A custom `BaseRetriever` runs one hand-written SQL statement. |
| Rerank | Yes, as a `RunnableLambda` only | `fastembed.TextCrossEncoder` called directly (D-6). |
| Prompt, model, output | Yes | `ChatPromptTemplate`, `ChatOpenAI(base_url=...)`, `StrOutputParser`, composed with LCEL. |
| Streaming to HTTP | Partly | `chain.astream()` feeds a FastAPI streaming response. |
| Evaluation | No | `ranx` over the retriever's output. |
| Stage 2 extraction | Yes | `ChatOpenAI.with_structured_output(<Pydantic schema>)` (D-10). |
| Stage 2 graph store | No | Plain SQL tables (D-9). No `Neo4jGraph`, no `GraphCypherQAChain`. |

---

### D-2 — Hybrid RAG is the MVP; GraphRAG is the final stage

```
STATUS:       ACCEPTED (captain, 2026-09-27, revised the same day)
DECISION:     The MVP is hybrid dense + lexical retrieval, rerank, and cited generation. GraphRAG comes after the MVP and after evaluation gives a baseline. GraphRAG must beat that baseline (R-GRAPH-2).
OPTIONS:      GraphRAG first; hybrid only; hybrid then GraphRAG.
CHOSEN:       Hybrid then GraphRAG. Captain decision.
COST:         The graph stage starts later. The MVP schema and module boundaries must admit additions without rewrites (constraint C-7).
DOOR:         two-way
CLASS:        HAND
VERIFIED:     n/a (scope decision)
REVISIT_IF:   The extraction probe (G-0) fails on every model the captain can run. Then stage 2 needs Q-11 (hosted extraction) or a smaller graph (metadata only).
```

---

### D-3 — PostgreSQL with pgvector replaces Qdrant

```
STATUS:       ACCEPTED (captain, 2026-09-27)
DECISION:     PostgreSQL 16 with pgvector holds chunks, embeddings, the full-text index, and (stage 2) the graph tables. Qdrant and qdrant-client are removed from the plan.
OPTIONS:      Qdrant (old plan); PostgreSQL + pgvector (current code); Neo4j.
CHOSEN:       PostgreSQL + pgvector. Captain decision; it is also what the code and scripts/setup.sh already build.
COST:         Qdrant gave server-side BM25 and RRF for free. Postgres has neither. The lexical side and the fusion become our SQL (D-4).
DOOR:         one-way (the storage layer and every query are written against it)
CLASS:        HAND
VERIFIED:     2026-09-27: local cluster PostgreSQL 16.15 online on :5432 (pg_lsclusters). Context7 /pgvector/pgvector: hnsw.ef_search defaults to 40 and caps the rows an HNSW scan returns.
REVISIT_IF:   Corpus above 1,000,000 chunks, or p95 retrieval latency above 500 ms at the deploy tier.
```

---

### D-4 — Lexical search and fusion inside Postgres

```
STATUS:       ACCEPTED (captain, 2026-09-27; final)
DECISION:     The lexical branch uses PostgreSQL full-text search. The fusion is Reciprocal Rank Fusion in one SQL statement. A custom LangChain BaseRetriever runs that statement.
              - Text search configuration: 'english', for the stored tsvector and for the query.
              - Stored tsvector: a generated column on chunks:
                setweight(to_tsvector('english', paper_title), 'A') || setweight(to_tsvector('english', heading_text), 'B') || setweight(to_tsvector('english', content), 'C'),
                with a GIN index.
              - Query side: websearch_to_tsquery('english', :query), with the query text as a bound parameter.
              - Lexical rank: ts_rank(tsv, query) ordered descending.
              - Dense rank: cosine distance on the pgvector HNSW index (vector_cosine_ops), ordered ascending, with SET LOCAL hnsw.ef_search = 100 in the same transaction.
              - Candidate depth: 50 rows per branch.
              - RRF: score = sum over branches of 1 / (60 + rank), rank starting at 1. k = 60.
              - Fusion shape: the two branches are combined with UNION ALL and GROUP BY chunk id (or FULL OUTER JOIN). Never an inner join, so a chunk found by one branch only still scores, and an empty branch leaves the other branch's results intact.
              - Output: the top 30 fused chunks go to the reranker.
OPTIONS:      (a) Postgres full-text + RRF in one SQL statement (chosen).
              (b) langchain-postgres PGVectorStore with HybridSearchConfig: rejected. Verified 2026-09-27: it runs two queries and fuses in Python (reciprocal_rank_fusion takes primary and secondary result lists), and it owns the table layout.
              (c) ParadeDB pg_search (true BM25): rejected for the MVP; a new extension to build and operate before a baseline shows it is needed.
              (d) VectorChord-bm25: rejected for the MVP; same reason as (c), plus a separate tokenizer extension.
              (e) LangChain EnsembleRetriever with BM25Retriever: rejected; an in-memory index outside the database, rebuilt at every start.
CHOSEN:       (a). One statement, one round trip, no new extension, and the captain writes and reads every line.
COST:         1. ts_rank is not BM25. It has no inverse document frequency and no BM25-style term-frequency saturation or length normalisation. A common word counts as much as a rare one.
              2. websearch_to_tsquery joins words with AND by default. A long natural-language question can match zero chunks. The lexical branch then contributes nothing, and the result is dense-only. The lexical branch therefore helps short keyword-style queries most.
              3. The 'english' parser splits some identifiers. Measured 2026-09-27 with ts_debug on this box:
                 "2005.11401" stays one token (float); "2005.11401v2" becomes "2005.11401" + "v2";
                 "bge-reranker-base" becomes "bge-reranker-bas", "bge", "rerank", "base";
                 "GPT-4" becomes "gpt" + "-4"; "Llama-3.1-8B" becomes "llama", "-3.1", "-8", "b"; "ResNet-50" becomes "resnet" + "-50";
                 "BAAI/bge-small-en-v1.5" becomes one "file" token; "RAG" becomes "rag"; "transformers" becomes "transform".
                 The same parser runs on both sides, so identical spellings match. A user who types "GPT 4" (space) gets "4", which does not match "-4".
              4. The golden set must hold exact-term questions (arXiv IDs, method names, dataset names, acronyms, version strings) so that the eval can see these costs (R-EVAL-1 a).
DOOR:         two-way. The chunks table does not change if the lexical branch changes; only the SQL statement changes.
CLASS:        HAND
VERIFIED:     2026-09-27.
              Context7 /langchain-ai/langchain-postgres: PGVector is deprecated since v0.0.14 in favour of PGVectorStore; PGVectorStore hybrid search uses a tsvector column and a Python fusion function (source file langchain_postgres/v2/hybrid_search_config.py).
              Context7 /pgvector/pgvector: hnsw.ef_search default 40 limits HNSW results; iterative scans exist from 0.8.0.
              Local psql 16.15: ts_debug output above; websearch_to_tsquery('english','transformers -vision "low rank"') gives 'transform' & !'vision' & 'low' <-> 'rank'; a stop-word-only query gives an empty tsquery with a NOTICE and no error.
              Local psql 16.15: to_tsvector(regconfig, text) and setweight are IMMUTABLE; array_to_string and concat_ws are STABLE, so they cannot appear in a generated column. The heading path is therefore stored as one TEXT column (heading_text), joined at ingest time.
REVISIT_IF:   (1) The eval shows the lexical branch misses the target chunk for more than 20% of exact-term golden questions: add a second tsvector with the 'simple' configuration as a third RRF branch, as a separate measured change.
              (2) The lexical-only Recall@30 is far below dense-only on keyword questions and the cause is IDF: evaluate pg_search as a measured change.
              (3) Fewer than 20% of golden questions get any lexical row: evaluate an OR-joined query as a measured change.
```

---

### D-5 — Embedder and reranker run on the CPU at every tier

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     fastembed runs BAAI/bge-small-en-v1.5 and BAAI/bge-reranker-base on the CPU (ONNX Runtime) on every hardware tier. The GPU holds only the LLM.
OPTIONS:      (a) CPU always. (b) fastembed-gpu on the same card as the LLM (old plan).
CHOSEN:       (a). It removes the old plan's startup-order trap (E3: vLLM claims a fraction of TOTAL card memory, so anything loaded first causes an OOM). It also frees about 1.2 GB of vRAM for KV cache. One query embedding costs milliseconds on CPU.
COST:         Reranking 30 passages on CPU is slower than on GPU. [Guessing] 1-3 s per query on a 6-core CPU; measure in SL-3.
DOOR:         two-way (the fastembed provider is one argument)
CLASS:        HAND
VERIFIED:     2026-09-27: fastembed 0.8.0 in .venv lists BAAI/bge-reranker-base in TextCrossEncoder.list_supported_models() and BAAI/bge-small-en-v1.5 (dim 384) in TextEmbedding.list_supported_models().
REVISIT_IF:   Rerank p95 above 2 s on the deploy tier.
```

### D-6 — Reranker is a RunnableLambda over fastembed

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     The rerank step is a plain function (query, documents) -> top 5 documents, placed in the LCEL chain with RunnableLambda.
OPTIONS:      (a) RunnableLambda over fastembed TextCrossEncoder. (b) LangChain CrossEncoderReranker with HuggingFaceCrossEncoder (needs sentence-transformers and torch in the serving environment). (c) A BaseDocumentCompressor subclass.
CHOSEN:       (a). No torch in the serving path; one function, one test.
COST:         No ContextualCompressionRetriever conveniences. None are needed.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-09-27: fastembed TextCrossEncoder.rerank(query, documents) returns scores (Context7 /qdrant/fastembed README).
REVISIT_IF:   A second reranker needs to be swapped by config.
```

### D-7 — One OpenAI-compatible client for every engine

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     The answer chain calls the LLM through langchain-openai ChatOpenAI(base_url=<engine>/v1). The engine changes per tier by config only: Ollama on the dev box, vLLM on GPU tiers.
OPTIONS:      (a) ChatOpenAI with base_url. (b) ChatOllama for dev plus ChatOpenAI for vLLM (two code paths).
CHOSEN:       (a). One code path; the old plan's engine-at-deploy-time property survives.
COST:         Engine-specific features (Ollama keep_alive, vLLM guided decoding options) go through extra_body, not typed arguments.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-09-27, Context7 /langchain-ai/docs: ChatOpenAI(base_url="http://localhost:8000/v1") for vLLM; Ollama base URL http://localhost:11434/v1.
REVISIT_IF:   An engine drops OpenAI compatibility for streaming.
```

### D-8 — Models per hardware tier

```
STATUS:       PROPOSED (tech-lead, 2026-09-27). The captain picks each slot. No model is swapped silently.
DECISION:     Keep the three models in decisions.md as the Tier 1 (12 GB GPU) defaults:
                hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4, BAAI/bge-small-en-v1.5, BAAI/bge-reranker-base.
              The embedder and reranker stay the same on every tier (a change forces re-ingest and resets the baseline).
              The generation model is a per-tier choice; see the tier table in 06-architecture.md.
              Tier 0 (dev box) cannot run the Tier 1 model. It needs a dev-only model (Q-10).
OPTIONS:      For Tier 0 generation: (a) llama3.2:3b in Ollama (same family, about 2 GB); (b) qwen3:8b in Ollama (already pulled, 5.2 GB, leaves under 2 GB for Postgres, the reranker, and the OS on a 7 GB box); (c) a remote GPU box.
CHOSEN:       Recommendation: (a) for Tier 0. It is a PREFERENCE, not a forced correction.
COST:         A 3B model writes weaker answers, so Tier 0 answer quality says nothing about Tier 1. Retrieval metrics do not depend on the LLM, so the baseline stays valid.
DOOR:         two-way for the generation model; one-way for the embedder (re-ingest).
CLASS:        BUY (pretrained models)
VERIFIED:     2026-09-27 via the Hugging Face API:
                hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4: exists, gated=False, licence llama3.1, weights 5.73 GB.
                Qwen/Qwen3-8B-AWQ 6.10 GB, Qwen/Qwen3-14B-AWQ 9.98 GB, Qwen/Qwen3-32B-AWQ 19.33 GB: exist, Apache-2.0, not gated.
                hugging-quants/Meta-Llama-3.1-70B-Instruct-AWQ-INT4: exists, 39.77 GB.
                KV cache per token from each config.json (bf16): Llama-3.1-8B 0.125 MiB, Qwen3-8B 0.141 MiB, Qwen3-14B 0.156 MiB, Qwen3-32B 0.25 MiB, Llama-3.1-70B 0.3125 MiB.
              `ollama list` on the dev box: qwen3:8b (5.2 GB) and glm-4.7-flash (19 GB) are present.
REVISIT_IF:   Q-1 answered; or the G-0 probe picks a different extraction model.
```

### D-9 — Stage 2 graph store: plain relational tables in the same Postgres

```
STATUS:       PROPOSED (tech-lead, 2026-09-27). Captain decides before G-1 (Q-14).
DECISION:     Store the graph as ordinary tables in the AKITA database: entities, chunk_entities (mentions), relations, authors, paper_authors, citations. Traverse with joins and, where needed, recursive CTEs. Run community detection (stage 2 v2 only) offline in Python over rows read from these tables.
OPTIONS:      (a) Plain relational tables (recommended).
              (b) Apache AGE: openCypher inside Postgres. LangChain has AGEGraph in langchain_community. Cost: another extension built from source (like pgvector), graph data stored as agtype in a separate schema, and awkward joins between AGE vertices and the chunks table that holds the vectors and tsvector.
              (c) Neo4j: best LangChain support (langchain-neo4j Neo4jGraph, Neo4jVector with hybrid search, LLMGraphTransformer, GDS Leiden in the free Community edition). Cost: a second database, a JVM beside Postgres on a 7 GB dev box, and every chunk stored twice or split across two stores.
CHOSEN:       (a). AKITA's graph queries are shallow: chunk -> entity -> chunk, paper -> cites -> paper, paper -> author -> paper. These are 1-2 joins. The graph branch then joins the RRF statement in the same database and the same transaction (C-3, C-7). No new extension.
COST:         No Cypher; multi-hop path queries beyond 2-3 hops get verbose in SQL. No built-in graph algorithms; Leiden or Louvain run in Python (networkx or igraph) as a batch step.
DOOR:         one-way-ish (the extraction writes into it; moving later means an export and a rewrite of the graph branch)
CLASS:        HAND
VERIFIED:     2026-09-27: Apache AGE supports PostgreSQL 11-18 and released on 2026-01-21 (web search); langchain_community AGEGraph exists (LangChain reference). Neo4j GDS Community edition includes Leiden and installs with NEO4J_PLUGINS (Neo4j docs via web search). Context7 /langchain-ai/langchain-neo4j: Neo4jVector supports SearchType.HYBRID with a fulltext keyword index.
REVISIT_IF:   A golden question class needs paths of 3 or more hops, or graph queries exceed 500 ms p95.
```

### D-10 — Stage 2 extraction uses with_structured_output and a fixed schema

```
STATUS:       PROPOSED (tech-lead, 2026-09-27). Decide at G-0 with the probe's numbers.
DECISION:     Extract entities per chunk with ChatOpenAI(...).with_structured_output(<Pydantic model>, method="json_schema"), against a closed type list: Method, Task, Dataset, Metric (and relation types USES, EVALUATED_ON, IMPROVES_ON, PROPOSES). Authors, categories, and citations never come from the LLM (D-12).
OPTIONS:      (a) with_structured_output + Pydantic (recommended).
              (b) LLMGraphTransformer. Verified 2026-09-27: it now lives in langchain-neo4j (from langchain_neo4j import LLMGraphTransformer); langchain-experimental is unmaintained. Parameters: allowed_nodes, allowed_relationships, strict_mode=True, node_properties, relationship_properties, ignore_tool_usage=False, additional_instructions. It returns GraphDocument objects.
              (c) Microsoft GraphRAG indexing pipeline: its own pipeline and parquet outputs, not LangChain, many LLM calls per chunk (entity + claim extraction, summarisation, community reports).
CHOSEN:       (a). The schema is ours, it is testable without a graph database, and it needs no neo4j driver dependency for a store we do not use. (b) stays the fallback if (a) needs more prompt work than the probe allows.
COST:         We write and own the extraction prompt. No free entity de-duplication; entity resolution (lower-case, strip, alias table) is our code.
DOOR:         two-way (extraction output is rows; the extractor can change)
CLASS:        HAND
VERIFIED:     2026-09-27: Context7 /langchain-ai/docs: with_structured_output(schema, method="json_schema") on ChatOpenAI. LangChain reference page for LLMGraphTransformer (parameters above).
REVISIT_IF:   The G-0 probe shows precision under 0.80 with (a) and at least 0.80 with (b) on the same model.
```

### D-11 — Extraction runs offline on the largest available hardware

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     Stage 2 extraction is an offline batch job. It may use a larger model than the serving model, on the HPC cluster or the biggest GPU available. The serving model does not need to be the extraction model.
OPTIONS:      (a) Offline, largest model available. (b) Same 8B model as serving.
CHOSEN:       (a). Extraction quality sets the ceiling of the graph, and extraction runs once per paper. An 8B 4-bit model is the known quality risk (RK-2).
COST:         Two model configurations to track. Re-extraction needs the big hardware again.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     Model sizes in D-8.
REVISIT_IF:   The G-0 probe shows the serving model is good enough (precision at least 0.80).
```

### D-12 — Metadata and citations come from APIs, not from the LLM

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     Title, authors, abstract, dates, and categories come from the arXiv API (id_list query, batches of up to 50 IDs, under the same 1 request per 3 s rule and the same flock as run_search.sh). Citation edges (stage 2) come from the Semantic Scholar Graph API references field, matched by arXiv ID.
OPTIONS:      (a) APIs. (b) Parse the reference section of each PDF with Docling and match strings. (c) Ask the LLM.
CHOSEN:       (a). Exact and cheap. The downloader today keeps only the title (SearchResult has arxiv_id and title), so metadata needs a separate step anyway.
COST:         A dependency on Semantic Scholar availability. Papers it cannot resolve get no citation edges (reported, R-GRAPH-1 b).
DOOR:         two-way
CLASS:        BUY (free external APIs)
VERIFIED:     2026-09-27 web search: Semantic Scholar returns references with externalIds including ArXiv; an API key gives 1 request per second; anonymous calls share a pool and can be throttled. api_main.py read: SearchResult holds arxiv_id and title only.
REVISIT_IF:   Semantic Scholar resolves fewer than 70% of the corpus.
```

### D-13 — Global search and community summaries wait

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     Stage 2 starts with local search only (entity-anchored graph branch in the RRF). Community detection, community summaries, and global search are R-GRAPH-3, promoted only by its trigger.
OPTIONS:      (a) Local first. (b) Full Microsoft-style local + global + DRIFT from the start.
CHOSEN:       (a). Community reports cost one LLM call per community per level and pay off only for corpus-level questions on a large corpus. At 50-200 papers, a person can read the abstracts.
COST:         No answer to "what are the themes of the corpus" until R-GRAPH-3.
DOOR:         two-way (communities are an additive table and a batch job)
CLASS:        HAND
VERIFIED:     2026-09-27, Context7 /microsoft/graphrag: query methods local, global, drift, basic; global search uses community reports at a Leiden hierarchy level.
REVISIT_IF:   The R-GRAPH-3 promotion trigger fires.
```

### D-14 — Stable chunk identity and additive schema

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     A chunk is identified by the SHA-256 of (arxiv_id, chunk_index, content). Ingest upserts on that hash. Stage 2 tables reference chunks.id and papers.arxiv_id with ON DELETE CASCADE. No stage 2 change alters a v1 column.
OPTIONS:      (a) Content hash. (b) BIGSERIAL only (re-ingest duplicates rows, breaks idempotency).
CHOSEN:       (a).
COST:         A chunking change produces new hashes, so a re-ingest must delete the paper's old chunks first (and their stage 2 rows cascade). The golden set labels chunks by (arxiv_id, text fragment), not by chunk id, so it survives re-chunking.
DOOR:         one-way (golden set and stage 2 depend on it)
CLASS:        HAND
VERIFIED:     n/a
REVISIT_IF:   none expected
```

### D-15 — No LLM-generated queries

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     The LLM never writes SQL or Cypher that AKITA runs. All database access uses fixed statements with bound parameters.
OPTIONS:      GraphCypherQAChain or a text-to-SQL chain.
CHOSEN:       Fixed statements. Context7 confirms GraphCypherQAChain refuses to start unless allow_dangerous_requests=True; its own docs call it an arbitrary-query risk. A small model also writes wrong queries.
COST:         Each new question type needs a new fixed query.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-09-27, Context7 /langchain-ai/langchain-neo4j errors page.
REVISIT_IF:   A golden question class that no fixed query answers.
```

### D-16 — CORRECTION to the old plan's E5 (licence gate)

```
STATUS:       CORRECTION (tech-lead, 2026-09-27)
DECISION:     pure-roaming-gem.md E5 says the Llama 3.1 model is licence-gated and needs huggingface-cli login. The Hugging Face API reports hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4 as gated=False today. The Llama 3.1 Community Licence terms still apply (C-8). Login is not needed for this repository.
VERIFIED:     2026-09-27, https://huggingface.co/api/models/hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4
REVISIT_IF:   The download asks for authentication.
```

### D-17 — /query streams chunked text/plain, not SSE

```
STATUS:       PROPOSED (tech-lead, 2026-09-27)
DECISION:     POST /query returns a FastAPI StreamingResponse with media type text/plain; charset=utf-8. The answer text streams first; a fixed separator line and the cited-paper list follow.
OPTIONS:      (a) Chunked text/plain. (b) Server-Sent Events, as the old plan and the old guide said.
CHOSEN:       (a). Cloudflare quick tunnels (the walking-skeleton demo URL) do not support SSE, and `curl -N` reads (a) with no client code.
COST:         No event types; the client splits answer and sources on the separator line. Browser EventSource cannot consume it.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-09-27, https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/ : "Quick Tunnels do not support Server-Sent Events (SSE)", 200 in-flight request limit, no SLA. Whether chunked text/plain streams through a quick tunnel is [Guessing]; SL-0 tests it.
REVISIT_IF:   A browser front end is built.
```

### D-18 — Deploy target is the Tier 1 RTX 3060 12 GB PC

```
STATUS:       ACCEPTED (captain, 2026-10-13)
DECISION:     AKITA deploys on one PC with these parts:
                CPU:         AMD Ryzen 5 5600 (6 cores, 12 threads)
                GPU:         NVIDIA RTX 3060 12 GB
                Motherboard: B550M DS3H
                RAM:         32 GB DDR4-3200 (TeamGroup T-Vulcan, 2 x 16 GB)
                Storage:     Lexar NM790 2 TB M.2 NVMe Gen 4
                PSU:         MSI MAG A650GL 650 W 80+ Gold
                Case:        DarkFlash DLM21 Mesh with fans
              This PC is Tier 1 in 06-architecture.md. It answers Q-1 and Q-2.
OPTIONS:      None recorded. The captain gave the parts list as final.
CHOSEN:       The parts list above.
COST:         PHP 51,950 (sum of the 7 line prices on the captain's slide).
              The 12 GB card holds 8B-class models only: Qwen3-14B AWQ leaves 0.71 GiB of KV cache (vRAM budget table).
              Stage 2 extraction on this card keeps risk RK-2 in full; a larger extraction model needs Tier 3 or Q-11.
DOOR:         one-way after purchase
CLASS:        BUY (hardware)
VERIFIED:     2026-10-13: the captain's cost estimation slide "BACK END (FINAL)".
              Not measured on the hardware. All Tier 1 numbers in 06-architecture.md stay estimates until SL-5.
EFFECT:       The D-8 trigger "Q-1 answered" fired. The D-8 Tier 1 defaults fit this PC, so D-8 does not change. D-8 stays PROPOSED.
              32 GB RAM and 6 cores are at or above the Q-2 default (16 GB, 6 cores). The D-5 rerank estimate already assumed a 6-core CPU.
              C-4 still holds for development: every v1 component must run on Tier 0.
REVISIT_IF:   A part changes before purchase; or SL-5 measures rerank p95 above 2 s on this CPU (D-5).
```
