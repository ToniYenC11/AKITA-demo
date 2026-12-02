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

---

Records D-19 to D-26 are captain decisions from 2026-12-01.
The tech-lead proposed D-22 to D-25 and the wording in D-26; the captain accepted them the same day.

### D-19 — Tier 1 models: the Qwen3 trio in the code

```
STATUS:       ACCEPTED (captain, 2026-12-01). The generator slot stays open to one A/B test (qwen3.5:9b, docs/specs/llm-ab-test.md).
SUPERSEDES:   D-5 (CPU at every tier), D-6 (fastembed reranker), and the Tier 1 model list in D-8.
DECISION:     Tier 1 uses the models that akita/ already uses:
                embedder   Qwen/Qwen3-Embedding-0.6B, 1024 dims, bf16, on the GPU (sentence-transformers)
                reranker   Qwen/Qwen3-Reranker-0.6B, bf16, on the GPU (sentence-transformers CrossEncoder)
                generator  qwen3:8b (Q4_K_M GGUF) on Ollama, with think set to false
              On Tier 0 (CPU dev box) the embedder and the reranker run on the CPU in float32, as the code does now.
              The challenger qwen3.5:9b replaces qwen3:8b only if it passes the decision rule in docs/specs/llm-ab-test.md.
OPTIONS:      (a) The code trio. (b) The decisions.md trio: Llama-3.1-8B-Instruct AWQ-INT4 on vLLM, bge-small-en-v1.5 and bge-reranker-base on the CPU (D-5, D-6, D-8).
CHOSEN:       (a). Retrieval scores are higher: MTEB English v2 retrieval 61.82 for the embedder, and 65.80 after the reranker. In the same table, bge-reranker-v2-m3 scores 57.03.
              All three models are Apache-2.0, so the Llama licence terms in C-8 no longer apply.
              No index and no baseline existed (experiments.jsonl was empty), so the change cost no reindex.
COST:         The vectors are 1024 dims, not 384, so the index is about 2.7 times larger.
              The reranker is too slow on a CPU (estimate: 30-60 s for 50 pairs), so Tier 1 needs it on the GPU, and the GPU is shared by three models.
              Ingest needs the GPU to embed at a useful speed.
              The rerank batch size must come from a measurement. If the CrossEncoder computes LM-head logits at every position, batch 16 costs about 2.7 GiB of activations (estimate). See D-23.
DOOR:         one-way for the embedder after the SL-2 baseline exists (reindex and new baseline). two-way for the reranker and the generator.
CLASS:        BUY (pretrained models)
VERIFIED:     2026-12-01: Hugging Face API (licence, gated, parameter count) and config.json (dimensions, context, KV heads) for all six candidate models.
              Hugging Face model cards Qwen/Qwen3-Embedding-0.6B and Qwen/Qwen3-Reranker-0.6B (score tables).
              ollama.com/library/qwen3/tags: qwen3:8b is 5.2 GB, 40K context.
              Context7 /huggingface/sentence-transformers: CrossEncoder loads Qwen3-Reranker as Qwen3ForCausalLM plus LogitScore.
              Not measured on the deploy GPU yet.
REVISIT_IF:   (1) The SL-2 golden set shows nDCG@5 for (a) not above a bge-small-en-v1.5 index on the same questions.
              (2) The A/B test in docs/specs/llm-ab-test.md picks qwen3.5:9b.
              (3) Measured peak VRAM on the deploy GPU leaves less than 0.5 GiB free with all three models loaded.
```

### D-20 — D-18 confirmed: the deploy GPU is the RTX 3060 12 GB; full parts list and OS

```
STATUS:       ACCEPTED (captain, 2026-12-01)
CONFIRMS:     D-18 (RTX 3060 12 GB). It replaces the D-18 RAM and storage lines with the exact parts, and it answers Q-5.
DECISION:     The deploy server has these parts:
                CPU:         AMD Ryzen 5 5600 (6 cores, 12 threads, no integrated graphics)
                GPU:         NVIDIA GeForce RTX 3060 12 GB (GDDR6, 192-bit)
                Motherboard: B550M DS3H
                RAM:         Kingston Fury 2 x 16 GB DDR4-3200
                Storage:     Kingston NV3 PCIe 4.0 NVMe (capacity not given)
                PSU:         MSI MAG A650GL 650 W 80+ Gold
                OS:          Ubuntu 26.04 LTS Server, headless (this answers Q-5)
              It stays Tier 1 in 06-architecture.md. The D-19 VRAM budget applies without change.
OPTIONS:      None. This records the actual parts.
CHOSEN:       The parts list above.
COST:         The RTX 3060 has 360 GB/s of memory bandwidth. LLM decode speed is limited by that number (estimates in D-23 and D-24).
              The 650 W PSU is above NVIDIA's 550 W required system power for the RTX 3060. Power is not a constraint.
              The RAM and storage brands differ from D-18. The PHP cost in D-18 may be out of date. No new price was given.
DOOR:         one-way after purchase
CLASS:        BUY (hardware)
VERIFIED:     2026-12-01: the captain's parts list (relayed by the coordinator session).
              nvidia.com RTX 3060 family page, RTX 3060 column: 12 GB GDDR6, 170 W graphics card power, 550 W required system power (footnote: based on an Intel Core i9-10900K PC).
              Memory bandwidth 360 GB/s (192-bit x 15 Gbps), from the Gigabyte GV-N3060 product page and PC Gamer's RTX 3060 12 GB review.
              Not measured on the hardware.
EFFECT:       Q-5 is answered: headless Ubuntu 26.04 LTS Server (captain, 2026-12-01). Driver and Secure Boot setup are in D-25.
              The NV3 capacity is still unknown. The captain reads it on the server (commands in the tech-lead report of 2026-12-01: lsblk, nvme list, smartctl).
REVISIT_IF:   A part changes.
```

### D-21 — Tier 0 dev LLM: qwen3:4b-instruct on Ollama

```
STATUS:       ACCEPTED (captain, 2026-12-01). This answers Q-10. The captain confirmed the tag qwen3:4b-instruct on 2026-12-01.
DECISION:     The CPU dev box (Tier 0) generates with the Ollama tag qwen3:4b-instruct.
              On ollama.com this tag has the same digest (0edcdef34593) as qwen3:4b-instruct-2507-q4_K_M: Qwen3-4B-Instruct-2507, Q4_K_M, 2.5 GB, 256K context.
              Set GENERATION_MODEL_ID to the full tag qwen3:4b-instruct-2507-q4_K_M on the dev box. The short tag is an alias that Ollama can move to a new build; the full tag names one build.
OPTIONS:      (a) qwen3:4b. (b) qwen3:4b-instruct. (c) llama3.2:3b (the demo's model). (d) qwen3:8b (too large for 7 GB RAM with the other models).
CHOSEN:       (b). It is the same family as the Tier 1 model, and its model card says it "supports only non-thinking mode", so no thinking text reaches the answer.
              (a) was rejected: qwen3:4b has the same digest (359d7dd4bcda) as qwen3:4b-thinking-2507-q4_K_M. That model "supports only thinking mode", and its template opens <think> by itself, so the output can hold only a closing </think>. akita/generation.py removes only a full <think>...</think> pair.
COST:         The dev answers come from a 4B model, so their quality says nothing about Tier 1. Retrieval metrics do not depend on the LLM.
              RAM: on the 7 GB dev box, both Qwen 0.6B models in float32 (about 2.4 GB each) plus the 2.5 GB LLM plus its KV cache are more than 7 GB (estimate). Run ingest with Ollama stopped. At query time, use a smaller num_ctx on Tier 0 (for example 4096 with max_context_tokens 2048).
DOOR:         two-way
CLASS:        BUY (pretrained model)
VERIFIED:     2026-12-01: ollama.com/library/qwen3/tags lists qwen3:4b-instruct, qwen3:4b-instruct-2507-q4_K_M, qwen3:4b-instruct-2507-q8_0, and qwen3:4b-instruct-2507-fp16. Digests compared on that page.
              Hugging Face READMEs of Qwen/Qwen3-4B-Thinking-2507 and Qwen/Qwen3-4B-Instruct-2507.
REVISIT_IF:   The dev box process is killed for memory during a query.
```

### D-22 — Ollama is the LLM engine on every tier

```
STATUS:       ACCEPTED (captain, 2026-12-01). Proposed by the tech-lead at the captain's request.
SUPERSEDES:   D-7 (one ChatOpenAI client, vLLM on GPU tiers), if accepted.
DECISION:     Tier 0, Tier 1, and the A/B test all serve the LLM with Ollama, through its native /api/chat endpoint with streaming.
              Ollama server settings on Tier 1: OLLAMA_NUM_PARALLEL=1, OLLAMA_FLASH_ATTENTION=1, OLLAMA_KV_CACHE_TYPE=q8_0, OLLAMA_KEEP_ALIVE=-1, OLLAMA_MAX_LOADED_MODELS=1.
              This record depends on the D-23 parameters. With the current code values, the queue argument in (1) fails at the slow end of the estimates.
OPTIONS:      (a) Ollama. (b) vLLM with Qwen/Qwen3-8B-AWQ and an OpenAI-compatible client.
CHOSEN:       (a). The deciding factors:
              1. Load. success_v1 and A-14 need one named person. Q-7 assumes 1-3 users at once.
                 D-23 sizes its parameters so that, with one request at a time, the third of 3 users who ask at the same time gets the full answer in about 49 s at the slow end (design budget 50 s, plus a 10 s margin to the one-minute limit).
                 One answer for one user takes about 16.6 s at the slow end, and the LLM part takes about 14.3 s.
                 With the current code values (8000 context tokens, fuse_k 50, no answer cap), the same case is about 55-60 s, and a long answer passes one minute. The argument holds only with D-23.
                 vLLM's continuous batching would shorten that queue. But the 3060 decode is limited by memory bandwidth, so 3 streams in one batch still share 360 GB/s. Each user then sees a slower stream, not a much earlier finish [Likely].
              2. One shared card. The embedder and the reranker run in the akita process on the same 12 GB. vLLM reserves a fixed fraction of total card memory at start, so the start order decides whether it runs out of memory (old plan E3). Ollama allocates only what the model needs.
              3. One engine on all tiers. The dev box (Qwen3 4B, CPU) and the A/B server already use Ollama. C-4 asks for a tier change by config only.
              4. The code is ready. demo/backend/answer.py and akita/generation.py call Ollama /api/chat. The demo streams Ollama's NDJSON lines through to its own NDJSON events (token, done, error), and demo/frontend/app.js reads those events. A change of engine would touch only the chat_stream function, so the door stays two-way.
              5. Ollama's format field takes a JSON schema, which the stage 2 extractor needs (D-10).
COST:         No continuous batching. Above 3 users at once, the third-user case passes one minute. The D-23 timeout then stops the request with an error, so the user does not wait longer.
              Prefill is probably slower than vLLM with Marlin AWQ kernels (not measured).
              D-1 (LangChain) and D-7 assumed ChatOpenAI. If LangChain stays, use its Ollama chat model, or keep the direct httpx call that the code uses (KD-8 stays open until the captain decides D-1).
DOOR:         two-way (one function talks to the engine)
CLASS:        BUY (engine)
VERIFIED:     2026-12-01 Context7 /ollama/ollama: OLLAMA_NUM_PARALLEL default 1 (envconfig/config.go); OLLAMA_KV_CACHE_TYPE q8_0 uses about half the memory of f16 (docs/faq.mdx); flash attention turns on by default where the hardware supports it; /api/chat format takes a JSON schema; systemd overrides through systemctl edit ollama.
              Read demo/backend/answer.py, demo/backend/app.py, and demo/frontend/app.js (readNdjson).
              Answer times are estimates from D-23, not measurements.
REVISIT_IF:   (1) More than 3 users at once is measured or planned (Q-7).
              (2) SL-5 measures the third-of-3-users case above 50 s with the D-23 parameters.
              (3) A model that the project needs has no Ollama build.
```

### D-23 — Query parameters at their maximum for the RTX 3060 (quality first, inside hard limits)

```
STATUS:       ACCEPTED (captain, 2026-12-01). Proposed by the tech-lead after the captain asked for the maximum parameters that give the most performant system.
              All speed numbers are estimates until SL-5 measures them. The formulas below recompute every value from the measurements.
GOAL:         "Most performant" means the best answer quality that the hard limits allow:
                more relevant passages reach the reranker, more complete passages reach the prompt, and answers are not cut off.
              Speed is a constraint, not the goal. Every speed lever that costs no quality is used, so the time budget goes to quality.
CONSTRAINTS:  C1  The third of 3 users who ask at the same time gets the full answer in under 60 s, at the SLOW end of every estimate.
                  Safety margin: 10 s, so the design budget is 50 s.
                  The margin covers what the slow-end estimates do not: HTTP and Python overhead, 3 users that compete for the same SQL and GPU,
                  error in the token estimate of context.py, and lower GPU clocks when the card is hot. 10 s is one sixth of the limit.
              C2  Peak VRAM (Ollama runner, qwen3:8b weights, KV cache at num_ctx, compute buffers, embedder, reranker at the chosen batch, two CUDA contexts)
                  leaves at least 1.0 GiB free of the usable card memory.
              C3  Time to first answer token for one user is at most 7 s at the slow end.
                  Reason: the answer stream starts before the 10 s point where a user stops attending to a wait, with 3 s to spare.
              Not a constraint: speed beyond C1 and C3. Time below the limits goes to quality.
MODEL:        Symbols. Slow-end estimate first, then the central estimate in brackets.
                P   prefill speed, tokens per second ................ 1200 [1600]  (assumed for 8B Q4_K_M on the 3060) [Guessing]
                D   decode speed, tokens per second ................. 40 [45]      (360 GB/s / 5.2 GB = 69 ceiling)
                R   rerank time per pair, s ......................... 0.067 [0.048] (pairs of about 450 tokens, batch 4)
                F   embed + two SQL queries + context SQL, s ........ 0.3 [0.2]
                O   prompt tokens that are not passages ............. 300          (system prompt, labels, question)
                k   real tokens / tokens estimated by context.py .... 1.15 [1.10]  (CHARS_PER_TOKEN 3.5 is an estimate)
                n   users who ask at the same time .................. 3
              Time for one user's request, with no queue:
                TTFT  = F + R x fuse_k + (k x max_context_tokens + O) / P
                Total = TTFT + num_predict / D
              Worst case for C1 (all GPU work of the 3 users runs one after another; in reality the rerank of user 2 overlaps the decode of user 1, so this is pessimistic):
                T3 = F + n x (R x fuse_k + (k x max_context_tokens + O) / P + num_predict / D)
FORMULAS:     Recompute in this order after SL-5. Use the 5th percentile of P and D and the 95th percentile of R, F, and O.
                1. U = (60 - 10 - F) / n                                  time per user in the queue
                2. Btt = 7 - F                                             rerank + prefill time allowed by C3
                3. num_predict = floor(D x (U - Btt))                      the decode time that C1 leaves after C3
                   If this is less than the measured p95 answer length A95, lower the C3 target until num_predict >= A95 x 1.1.
                4. Choose fuse_k (default 30, see TRADE-OFFS).
                5. max_context_tokens = floor(((Btt - R x fuse_k) x P - O) / k)
                6. num_ctx = ceil((max_context_tokens + 2048) / 256) x 256   (the QueryConfig check needs max_context_tokens + 2048)
                7. KV GiB = num_ctx x 0.1406 / 1024 at f16 (0.0703 at q8_0)  (Qwen3-8B: 36 layers x 8 KV heads x 128 dims x 2 x 2 bytes)
                8. rerank batch = floor((Vusable - 1.0 - Vfixed - KV) / a)
                   Vfixed = Ollama context 0.3 + weights 4.84 + compute 0.6 + akita context 0.4 + embedder 1.21 + reranker weights 1.11 = 8.46 GiB [estimate]
                   a = peak rerank activation per pair, from torch.cuda.max_memory_allocated() at two batch sizes (the slope).
                   Worst case a = 880 tokens x 151,669 vocab x 2 bytes = 0.249 GiB, if the CrossEncoder computes LM-head logits at every position.
                   Vusable = total card memory minus the memory in use with nothing loaded. Estimate: 11.7 GiB.
                9. If the batch from step 8 is less than 2, use OLLAMA_KV_CACHE_TYPE=q8_0 and repeat step 8.
TRADE-OFFS:   The three quality parameters buy different amounts per second at the slow end:
                1 s of decode   = 40 answer tokens       (num_predict)
                1 s of rerank   = 15 more candidate pairs (fuse_k)
                1 s of prefill  = about 1040 passage tokens (1200 / k; max_context_tokens)
              C3 fixes the sum of rerank and prefill time at 6.7 s. C1 then gives the rest to decode. So the only open choice is rerank against prefill.
                fuse_k 30: rerank 2.0 s, prefill 4.7 s, max_context_tokens 4600, 920 tokens per passage
                fuse_k 40: rerank 2.7 s, prefill 4.0 s, max_context_tokens 3900, 780 tokens per passage
                fuse_k 50: rerank 3.4 s, prefill 3.4 s, max_context_tokens 3200, 640 tokens per passage
              Choice: fuse_k 30.
                The project's retrieval guardrail is recall@30 (PROJECT.json ml.metric_guardrails), so the reranker sees exactly the set that the eval measures.
                Candidates 31-50 in RRF order rarely reach the top 5 after reranking [Likely]. The 20 extra pairs cost 1.3 s, which is about 1400 passage tokens, or 30 percent of the context.
                More complete passages help the groundedness judgement (A-10) directly.
              If C3 were 10 s instead of 7 s: max_context_tokens about 7700, but num_predict falls to about 270, and answers get cut off more often.
              The 7 s choice keeps a cap of about 1.5 times a concise cited answer, and the first token stays under 10 s.
              Rule after SL-5: set num_predict from the measured answer lengths first (step 3), then give all remaining C3 time to context (step 5).
DECISION:     Start values from the slow-end estimates. Arithmetic: U = (50 - 0.3) / 3 = 16.57 s; Btt = 6.7 s.
                parameter            code now   start value   arithmetic or reason
                retrieve_k           50         100           SQL on fewer than 100k chunks costs tens of ms more [Estimate]. Deeper lists give RRF more overlap. No quality cost
                ef_search            100        200           Must be at least retrieve_k, or HNSW returns fewer rows (retrieval.py comment)
                fuse_k               30 (was 50) 30           TRADE-OFFS. R x 30 = 2.0 s
                rerank batch         16         4             Step 8: 11.7 - 1.0 - 8.46 - 0.91 (KV f16) = 1.33 GiB; 1.33 / 0.249 = 5.3, so 4. Batch changes speed, not quality. Use 16 or more if the measured a is small
                MAX_PAIR_LENGTH      1024       1024          The longest pair is about 880 tokens (512 chunk + 1000-character question + template), so 1024 never cuts text. A larger value adds nothing
                context_k            5          5             The maximum that keeps at least about 700 tokens per passage is floor(4600 / 700) = 6. 5 keeps 920 tokens per passage and matches A-9
                max_context_tokens   8000       4600          Step 5: ((6.7 - 2.0) x 1200 - 300) / 1.15 = 4633
                num_ctx              10240      6656          Step 6: ceil(6648 / 256) x 256
                num_predict          none       384           Step 3: 40 x (16.57 - 6.7) = 394, rounded down
                expand_to_parent     True       True          Complete sections are the quality goal. context.py cuts a section to the budget
                KV cache type        f16        f16           0.91 GiB at 6656 fits C2. q8_0 is the lever only if step 8 gives a batch under 2
                REQUEST_TIMEOUT      180 s      55 s read     See TIMEOUT
              Check at the slow end:
                TTFT  = 0.3 + 2.0 + (1.15 x 4600 + 300) / 1200 = 0.3 + 2.0 + 4.66 = 6.96 s  (C3: at most 7 s)
                Total = 6.96 + 384 / 40 = 16.6 s
                T3    = 0.3 + 3 x (2.0 + 4.66 + 9.6) = 49.1 s  (C1: at most 50 s, plus the 10 s margin)
                VRAM  = 8.46 + 0.91 + 4 x 0.249 = 10.37 GiB of 11.7; 1.33 GiB free  (C2: at least 1.0)
              Values with the central estimates (P 1600, D 45, R 0.048, F 0.2, k 1.10), for comparison only:
                num_predict 440, fuse_k 30, max_context_tokens 7500, num_ctx 9728, KV f16 1.34 GiB, rerank batch 3 (or 6 with q8_0)
                TTFT 7.0 s, total 16.8 s, T3 about 49.9 s.
              Do not use the central values before SL-5 confirms them.
TIMEOUT:      httpx timeouts apply per operation (connect, read, write, pool). They are not a total deadline (Context7 /encode/httpx).
              Ollama sends no bytes while a request waits in its queue, so a read timeout of 55 s covers the queue wait and the time to the first token.
              In a stream, each new chunk resets the read timer. So the query API must also stop the stream at 58 s after the request arrives,
              and send an error event. With these two limits, no user waits a full minute.
FREE LEVERS:  These cost no answer quality. Use all of them.
                OLLAMA_FLASH_ATTENTION=1 ........ exact attention, less memory, faster prefill on long prompts
                OLLAMA_KEEP_ALIVE=-1 ............ the model never unloads, so no request pays the 3-5 s load
                warm-up at service start ........ one request with a full-length prompt, so the first user does not pay for buffer allocation
                OLLAMA_NUM_PARALLEL=1 ........... one request gets the whole GPU, so each answer is as fast as possible
                prompt prefix cache ............. Ollama keeps the KV cache of the previous prompt and reuses the matching start [Likely].
                                                  Keep SYSTEM_PROMPT first and byte-identical. It saves the prefill of about 150-250 tokens per request
                reranker in bf16 with SDPA ...... already in the code
                LM-head logits at the last position only ... if SL-5 shows the CrossEncoder computes all positions, compute only the last.
                                                  It is the same score, with less time and less memory, and it allows a larger batch
                rerank pairs sorted by length ... less padding per batch [check whether sentence-transformers already sorts]
                rerank of one user during the decode of another ... rerank is compute-bound and decode is memory-bound, so they overlap on the GPU [Guessing].
                                                  The API runs rerank in its thread pool. C1 does not count this gain, so it adds margin
                nvidia-smi -pm 1 ................ the GPU does not sleep between requests
              Not worth the code: pre-tokenizing passages. context.py estimates tokens from characters in microseconds.
LEVERS THAT COST QUALITY:
                fuse_k, max_context_tokens, context_k, num_predict ... the trade-offs above
                OLLAMA_KV_CACHE_TYPE=q8_0 ....... halves the KV cache. Ollama's FAQ says the quality loss is usually not noticeable, but it is not zero.
                                                  Use it only when C2 fails with f16
                think true ...................... reasoning may help, but it costs 200-1000 decode tokens (5-25 s). It stays false
OPTIONS:      (a) Maximise quality under C1-C3 with the formulas above. (b) The earlier fixed values (4000 tokens, fuse_k 30, num_predict 400).
CHOSEN:       (a). It gives 15 percent more context than (b) at the same limits, and the captain can recompute it from measurements without the tech-lead.
COST:         Everything rests on P, D, R, and k, which nobody has measured. If the slow-end values are still optimistic, C1 fails, and the 58 s deadline stops the third user with an error instead.
              Each passage gets about 920 tokens instead of about 1600 in the code now, so parent sections get cut more often.
              The 384-token cap can cut off a long answer. The run records done_reason "length" for that case.
DOOR:         two-way (config values)
CLASS:        HAND
VERIFIED:     2026-12-01: akita/query.py defaults read (retrieve_k 50, fuse_k 50, context_k 5, max_context_tokens 8000, num_ctx 10240, PROMPT_AND_ANSWER_TOKENS 2048).
              akita/context.py: CHARS_PER_TOKEN = 3.5. akita/retrieval.py: HNSW_EF_SEARCH = 100. akita/reranking.py: MAX_PAIR_LENGTH 1024, RERANK_BATCH_SIZE 16.
              akita/generation.py: REQUEST_TIMEOUT 180 and no num_predict.
              Context7 /encode/httpx: per-operation timeouts. Context7 /ollama/ollama: flash attention, KV cache types, NUM_PARALLEL default 1.
              GPU bandwidth and memory from D-20. Speed numbers are estimates, not measurements.
MEASURE:      In SL-5 on the RTX 3060, for 20 golden questions, one user and then 3 users at the same time:
                P from Ollama prompt_eval_count / prompt_eval_duration
                D from eval_count / eval_duration
                R from the rerank time divided by the pair count, at the chosen batch
                F from the time of embed, both SQL queries, and context assembly
                O and k from prompt_eval_count compared with the max_context_tokens budget that context.py used
                A95 from eval_count with no cap
                a from torch.cuda.max_memory_allocated() after one rerank at batch 4 and at batch 8
                Vusable from nvidia-smi with nothing loaded
                TTFT, total, and T3 at the start values, to check the model against reality
              Then run FORMULAS 1-9 and write the new values into this record's successor.
REVISIT_IF:   A measured P, D, R, k, or a differs from its slow-end value by more than 20 percent; or the measured T3 at the start values is above 50 s.
```

### D-24 — Stage 2 extraction: qwen3:14b on the deploy server only, one night at a time

```
STATUS:       ACCEPTED (captain, 2026-12-01). The captain rejected full rebuilds on ASTI: ASTI is for the LLM A/B test only (docs/specs/llm-ab-test.md).
              The G-0 probe still decides the extraction quality (D-10, D-11).
AMENDS:       D-11 (offline, largest hardware). The deploy server is the only place for the offline batch.
CONTEXT:      Q-9 answered by the captain on 2026-12-01: the corpus is under 200 papers now and is expected to grow to 500. The field is not given.
DECISION:     1. The extractor is qwen3:14b (Q4_K_M, 9.3 GB) on Ollama, with think false, temperature 0, and the format field set to the extraction JSON schema.
                 Every run of the extractor uses the same model digest, so all rows in the graph come from one extractor.
              2. Initial build (under 200 papers): on the deploy server, over 2-3 nights or one weekend.
              3. Growth to 500 papers: incremental. Each night, the batch extracts only the papers that have no extraction rows for the current extractor version.
                 The akita API and the serving model stop during the batch window, so the 14B model has the whole card.
                 The batch writes its result per paper in one transaction, so a stop costs at most one paper, and the next night continues.
              4. Full rebuild (when the extractor model, prompt, or schema changes): on the deploy server, with the same incremental batch.
                 The new extractor version makes every paper "not yet extracted", so the nightly batch rebuilds the graph over several nights.
                 Retrieval keeps the old extractor version's rows until the new version covers every paper, then switches in one step.
OPTIONS:      (a) Deploy server, incremental, plus rebuilds on ASTI. (b) Deploy server only, rebuilds there too. (c) ASTI for everything. (d) A hosted API (Q-11).
CHOSEN:       (b). The captain wants ASTI for the A/B test only. Incremental work at 500 papers fits the deploy server, and a rebuild reuses the same batch with no export or import code.
              Estimates on the RTX 3060 (decode 22-30 tokens per second; about 700 input and 250 output tokens per chunk; 30 chunks per paper):
                9-12 s per chunk, so 4.5-6 min per paper with one stream.
                One 6-hour night: about 60-80 papers.
                Initial build of 200 papers: about 15-20 h.
                Growth from 200 to 500 papers: 300 papers, about 4-5 nights in total, spread over the growth.
                Full rebuild of 500 papers: about 37-50 h, that is 6-8 nights, or a long weekend with the demo offline.
              VRAM on the deploy server (estimate): weights 8.7 GiB + KV at 4096 tokens 0.63 GiB + compute 0.6 GiB + CUDA context 0.3 GiB = about 10.2 GiB of about 11.7 GiB usable.
              RAM: 32 GB holds the 9.3 GB file in the page cache, PostgreSQL, and the batch process with more than 15 GB free.
              Power: the RTX 3060 is rated 170 W. The system draws about 250-300 W under the batch (estimate), under half of the 650 W PSU.
COST:         The demo is offline during each night window.
              A full rebuild at 500 papers takes 6-8 nights. Until it finishes, the graph branch serves the old extractor version.
              Retrieval must filter graph rows by extractor version. That is a schema requirement for the graph tables.
              Thinking left on would multiply every time by 3-5.
              Thermals: log the core temperature and the throttle reasons (nvidia-smi --query-gpu=temperature.gpu,power.draw,clocks_throttle_reasons.active --format=csv -l 30). A lower power limit (nvidia-smi -pl) is optional, for heat or fan noise only.
DOOR:         two-way
CLASS:        HAND (the batch job), BUY (the model)
VERIFIED:     2026-12-01: ollama.com/library/qwen3/tags (qwen3:14b 9.3 GB, 40K). KV per token from D-8 (config.json, 2026-09-27). NVIDIA RTX 3060 page (170 W, 550 W). Bandwidth from D-20.
REVISIT_IF:   G-0 precision with qwen3:14b is under 0.80; the measured time per chunk on the RTX 3060 is above 15 s; the corpus target passes 500 papers; a full rebuild takes more than 10 nights; or the nightly backlog grows for 7 nights in a row.
```

### D-25 — Deploy host setup on headless Ubuntu 26.04 LTS Server

```
STATUS:       ACCEPTED (captain, 2026-12-01), with the Secure Boot recommendation in item 7.
DECISION:     1. Driver: install the server driver with ubuntu-drivers install --gpgpu, then check the package with dpkg -l | grep nvidia, and install the matching nvidia-utils-<version>-server for nvidia-smi.
                 Do not install a system CUDA toolkit. The torch cu126 wheels and Ollama bring their own CUDA runtime and need only the driver.
              2. Ollama: native install with its systemd unit ollama.service. Settings from D-22 go in systemctl edit ollama. It listens on 127.0.0.1 only.
              3. PostgreSQL: Docker with the existing docker-compose.yml. It needs no GPU, so the NVIDIA Container Toolkit is not needed.
                 Two compose changes are needed (captain's edit): restart: unless-stopped, and bind the port as 127.0.0.1:${POSTGRES_PORT}:5432. Docker port rules go around ufw, so the current binding opens PostgreSQL to the LAN.
              4. akita API: a systemd unit that runs uvicorn through uv with --extra gpu, as a non-root user, with EnvironmentFile pointing at .env, After= and Wants= on ollama.service and docker.service, and Restart=on-failure.
              5. GPU persistence: nvidia-smi -pm 1 at boot (or the nvidia-persistenced service from the driver), so the first query does not wait for the GPU to wake.
                 A power limit (nvidia-smi -pl) is optional, for heat or noise only. It needs its own boot unit, because it does not survive a reboot.
              6. Remote access: SSH with keys only, ufw allows SSH from the LAN only. The outsider demo uses the tunnel from D-17. Ollama port 11434 and PostgreSQL port 5432 are never exposed.
              7. Secure Boot stays ON. The driver comes only from ubuntu-drivers, which installs the signed prebuilt modules (linux-modules-nvidia-<branch>-server-<flavour>). Do not install nvidia-dkms packages, do not use --include-dkms, and do not use the NVIDIA .run installer.
                 Before the install, run sudo ubuntu-drivers list --gpgpu and pick the newest -server branch it lists for the RTX 3060 (the -server-open variant is also correct for Ampere [Likely]).
                 After the install, check: mokutil --sb-state shows "SecureBoot enabled"; apt-cache policy linux-modules-nvidia-<branch>-server-$(uname -r) shows an installed version; nvidia-smi shows the card.
OPTIONS:      (a) Headless server as above. (b) Ubuntu Desktop. (c) Ollama in Docker with the NVIDIA Container Toolkit.
CHOSEN:       (a). No display server means no desktop process holds VRAM. The Ryzen 5 5600 has no integrated graphics, so a desktop session would use the RTX 3060.
              (c) adds a toolkit and a second GPU path for no gain, because the native install already has a systemd unit.
COST:         The first driver install and the BIOS setup need a monitor and a keyboard once.
              Secure Boot (item 7): the signed prebuilt modules work with Secure Boot and need no key enrolment, and kernel updates bring matching modules through apt. So Secure Boot adds no maintenance on the stock Ubuntu kernel, and it blocks unsigned kernel modules and boot-level malware.
              The cost appears only if a DKMS driver is ever needed (a custom kernel, or a branch with no prebuilt module for the 26.04 kernel). DKMS modules are not signed with Canonical's key, so the first boot then asks for a key enrolment at the console. On a headless server that needs a monitor again. If that happens, enrol the key once at the console. Do not turn Secure Boot off.
              Which -server branches Ubuntu 26.04 offers for the RTX 3060 is not checked. ubuntu-drivers list --gpgpu on the server answers it.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-12-01: Ubuntu Server documentation "NVIDIA drivers installation" (ubuntu-drivers list --gpgpu, install --gpgpu; ubuntu-drivers installs "only the pre-built, signed drivers which are known to work with Secure Boot"; DKMS drivers "are not signed with Canonical's key and thus do not support secure boot"). The page names no Ubuntu release and no branch above 550. Context7 /ollama/ollama docs/linux.mdx and docs/faq.mdx (systemctl edit ollama). Read docker-compose.yml (no restart policy; ports bound on all interfaces).
REVISIT_IF:   The driver package that ubuntu-drivers picks is not a -server package; or Postgres is reachable from another LAN host.
```

### D-26 — One fixed refusal sentence, in the prompt and in the code

```
STATUS:       ACCEPTED (captain, 2026-12-01), including the exact wording below.
DECISION:     1. One sentence is the refusal text for every path:
                   The library does not contain an answer to this question.
              2. akita/generation.py holds it once, in NOT_FOUND_TEXT. The no-context path (not_found) returns it.
              3. SYSTEM_PROMPT uses the same constant. The rule "If the passages do not contain the answer, say so plainly and stop" is replaced with:
                   If the passages do not contain the answer, reply with exactly this sentence and nothing else: <NOT_FOUND_TEXT>
                 Build the prompt from the constant, so the two texts can never differ.
              4. A refusal has no citation labels and no Sources list.
              5. A-11 passes as written: at least 4 of 5 unanswerable questions return a text equal to NOT_FOUND_TEXT after strip().
OPTIONS:      (a) The demo's sentence (demo/backend/answer.py SYSTEM rule 4). (b) akita's current NOT_FOUND_TEXT: "I could not find anything in the indexed documents that addresses this question." (c) A new sentence.
CHOSEN:       (a). It was already used in the demo prompt, so the captain has seen the model follow it.
              It is one short declarative sentence with no first person, no hedge, and no quote marks, so a small model can copy it exactly.
              It names the corpus as "the library", which is the word the demo interface uses.
              (b) is longer and in the first person, and the current prompt does not ask the model to copy it, so A-11 cannot pass with it.
COST:         Exact match is strict. If the model adds a citation, quote marks, or a second sentence, the answer does not count as a refusal. A-11 allows one such miss in 5.
              "Library" is a product word. If the interface later calls the corpus something else, the sentence and A-11 change together.
              The code change (NOT_FOUND_TEXT and SYSTEM_PROMPT) is the captain's to write (C-2).
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-12-01: read demo/backend/answer.py (SYSTEM rule 4: reply exactly "The library does not contain an answer to this question."), akita/generation.py (NOT_FOUND_TEXT and SYSTEM_PROMPT), and QA row A-11 in docs/qa/test-plan.json.
REVISIT_IF:   The A/B run or A-11 shows fewer than 4 of 5 exact refusals for the chosen model.
```

### D-27 — The plan documents follow the code: six resolutions of doc/code disagreements

```
STATUS:       ACCEPTED (captain, 2026-12-02). The tech-lead listed the disagreements; the captain decided each one.
SUPERSEDES:   D-7 (already superseded by D-22) and the LangChain chain in D-1 for the answer path only.
              The "one SQL statement with UNION ALL" part of D-4. The rest of D-4 stays.
              The papers-and-chunks data model and the content-hash chunk identity in D-14. Delete-then-insert per document stays.
DECISION:     1. answer-chain ("Go Ollama"): generation.generate calls Ollama /api/chat directly with httpx.
                 OLLAMA_URL and GENERATION_MODEL_ID come from the environment (akita/config.py).
                 Models: qwen3:8b on the deploy server (D-19), qwen3:4b-instruct on the dev box (D-21).
                 Values from D-23: num_ctx 6656, num_predict 384, KV cache f16, 55 s httpx read timeout, and a 58 s total stop in the query API.
                 The refusal sentence is the D-26 sentence.
              2. Retriever and context: the D-23 values.
                   retrieve_k 100 (one value for dense and sparse), ef_search 200 (at least retrieve_k), rrf_k 60, fuse_k 30,
                   context_k 5, max_context_tokens 4600, rerank batch 4 (raise it if the measured VRAM allows), MAX_PAIR_LENGTH 1024, expand_to_parent True.
                 Retrieval is two separate searches (search_dense, search_sparse) fused in Python (akita/fusion.py), not one SQL statement with UNION ALL.
              3. Rerank ("Go for the spec signature"): the target is rerank(query, docs, top_n).
                 The code is rerank(question, candidates: list[FusedCandidate], limit, batch_size). The author renames it.
                 The element type of docs and the place of batch_size are open.
              4. Models ("All models will be based on Qwen"): the akita plan documents name sentence-transformers Qwen/Qwen3-Embedding-0.6B (1024 dims)
                 and Qwen/Qwen3-Reranker-0.6B. They no longer name fastembed, bge-small-en-v1.5, bge-reranker-base, or 384 dims.
              5. Data model ("Prioritize the code"): the documents use akita/schema.sql: ingested_documents, chunks, index_metadata, and doc_id = SHA-256 of the PDF.
                 arxiv_id stays only as a planned field of the planned papers table (spec paper-metadata), which references ingested_documents(doc_id).
              6. Corpus ("Go for the code"): corpus.iter_pdfs walks --data-root ./data recursively, in sorted path order.
OPTIONS:      For each item: (a) change the documents to the code, or (b) change the code to the documents.
CHOSEN:       (a) for items 1, 4, 5, 6. For item 2, the D-23 values, which neither the code nor the old specs hold yet.
              For item 3, the spec signature, which the code must adopt.
              The deciding factor: the code is the current state (CLAUDE.md), and D-19, D-22, D-23, and D-26 were already accepted.
COST:         The code still holds the old values (50/100/50/5/8000/10240/none/16/180 s) and the old refusal text until the author applies D-23 and D-26.
              Until then the specs and the code disagree on purpose.
              The lexical tsvector loses the title and heading weights of the old schema spec, because the code indexes the chunk text only.
              The paper title and the arXiv ID are not in any built table, so R-GEN-1 (d) waits for paper-metadata.
              Chunk IDs are doc_id plus the chunker index, so a re-chunk changes every chunk_id of that document.
DOOR:         two-way (documents and config values)
CLASS:        HAND
VERIFIED:     2026-12-02: read akita/schema.sql, akita/chunking.py, akita/embedding.py, akita/ingest.py, akita/pipeline.py, akita/storage.py,
              akita/manifest.py, akita/corpus.py, akita/retrieval.py, akita/fusion.py, akita/reranking.py, akita/context.py, akita/generation.py,
              akita/config.py, akita/query.py, scripts/offline_ingest.py, the Makefile, and docker-compose.yml.
REVISIT_IF:   The author changes a value, a signature, or a table in the code that a spec names; or SL-5 measurements replace the D-23 start values.
```

### D-28 — KV cache q8_0 first, paper-metadata order, rerank types, and the old plan files

```
STATUS:       ACCEPTED (captain, 2026-12-02).
SUPERSEDES:   The KV cache start value f16 in D-23 (DECISION table and FREE LEVERS) and in D-27 item 1.
              D-22's server setting OLLAMA_KV_CACHE_TYPE=q8_0 stands.
              The open points "element type of docs" and "place of batch_size" in D-27 item 3.
DECISION:     1. KV cache: q8_0 first, because it uses fewer bytes.
                 Change to f16 only after a measurement on the deploy GPU shows the room for it (D-23 C2: at least 1.0 GiB free).
                 Estimate at num_ctx 6656 (D-23 FORMULAS step 7): q8_0 0.46 GiB, f16 0.91 GiB. Peak VRAM at rerank batch 4: 9.92 GiB (q8_0) or 10.37 GiB (f16) of about 11.7 GiB.
              2. The planned papers table has doc_id with a foreign key to ingested_documents(doc_id) ON DELETE CASCADE.
                 paper-metadata runs after index for the same PDF.
              3. Rerank target signature: rerank(query, docs: list[FusedCandidate], top_n) -> list[RerankedCandidate].
              4. The rerank batch size lives in QueryConfig as rerank_batch_size, default 4.
              5. Old plan files ("Go for the Ollama"): the claims about LangChain, ChatOpenAI, vLLM, and fastembed become Ollama and Qwen3 in
                 01-assumptions.md (AS-4), 04-build-order.md (SL-4, SL-5 knowledge gates), 05-risks.md (RK-8), STATE.json (D-1 and D-4 summaries),
                 the query-api health check (Ollama GET /api/tags, as the demo does), and 06-architecture.md (Tier 2 and 3 rows, the VRAM table, learning debt, the CLAUDE.md row).
                 History rows (rejected alternatives, obsolete files) and 00-requirements Q-7 stay as they are, marked historical.
              6. The 06-architecture.md decision summary table gets rows for D-19 to D-28.
              7. Test file names in the spec commands stay. The captain adds those files after the plan is done.
OPTIONS:      Item 1: (a) q8_0 first, (b) f16 first (D-23). Items 3 and 4: the code types and a QueryConfig field, or new types and a module constant.
CHOSEN:       Item 1 (a): fewer bytes leave more VRAM margin until SL-5 measures. The other items: the captain's choices.
COST:         Item 1: q8_0 is not lossless. Ollama's FAQ says the quality loss is usually not noticeable, but it is not zero (D-23 LEVERS THAT COST QUALITY).
              Item 2: a papers row cannot exist for a PDF that index has not written.
              Item 4: one more QueryConfig field that the eval harness can sweep.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-12-02: D-22, D-23, and D-27 read again. KV arithmetic from D-23 FORMULAS step 7 and the D-23 Vfixed estimate (not measured).
              akita/query.py has no rerank_batch_size; akita/reranking.py uses RERANK_BATCH_SIZE 16.
REVISIT_IF:   SL-5 measures free VRAM at q8_0 above 1.0 GiB plus the f16 extra (0.46 GiB at num_ctx 6656); or A/B or eval results show a q8_0 quality loss.
```

### D-29 — Golden set follows the code, llm-ab-test component, production uploads

```
STATUS:       ACCEPTED (captain, 2026-12-02).
SUPERSEDES:   The eval.md golden set format eval/golden_set.jsonl (JSONL with arxiv_id fragments and grades).
              The "if the API accepts uploads" conditions on SEC-2, SEC-6, and SEC-11 in query-api.md.
DECISION:     1. The golden set is evaluation/golden.yaml, as the code reads it: a YAML list of id, question, optional kind, expect_text, optional expect_doc, optional note.
                 A chunk is relevant when its text contains every expect_text substring, case-insensitive.
              2. llm-ab-test is a component in .claude/PROJECT.json, stage AWAITING-REVIEW, code evaluation/ab_llm.py.
              3. The production query-api accepts admin PDF uploads (POST /documents) and serves stored PDFs (GET /documents/{doc_id}/pdf).
                 SEC-1, SEC-2, SEC-3, SEC-6, SEC-9, and SEC-11 apply without conditions.
OPTIONS:      Item 1: (a) the code format, (b) the spec format. Item 3: (a) uploads in production, (b) ingest only through make ingest.
CHOSEN:       Item 1 (a): "prioritize the code". Item 3 (a): captain's choice.
COST:         Item 1: no graded relevance, so ndcg@5 in eval.md has only binary grades until the YAML gets a grade key.
              Item 3: the API process takes untrusted input, so SEC-1 to SEC-3 become blockers for the first public deploy.
DOOR:         two-way
CLASS:        HAND
VERIFIED:     2026-12-02: evaluation/run_eval.py reads golden.yaml with expect_text and skips kind unanswerable; evaluation/ab_llm.py exists.
REVISIT_IF:   The eval needs graded relevance, or uploads move to a separate admin service.
```
