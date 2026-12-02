# Scope

The captain edits these lists.
Tech-lead does not treat them as accepted until the captain marks them.

## v1 — the MVP (5 items)

1. R-ING-1: Ingest arXiv PDFs into Postgres chunks with metadata, idempotently.
2. R-RET-1: Hybrid retrieval (pgvector + Postgres full-text, two searches fused by RRF in Python) and the Qwen3 reranker.
3. R-EVAL-1: A golden set of at least 30 questions and a baseline in experiments.jsonl.
4. R-GEN-1: A cited answer or a fixed refusal, through a direct Ollama `/api/chat` call.
5. R-API-1: A streaming POST /query and GET /health that a named outsider uses from their own device.

## v2 — the final product stage (GraphRAG), each with its promotion trigger

| Item | Promotion trigger |
|---|---|
| R-GRAPH-1 Knowledge graph (authors, citations, extracted concepts) in Postgres tables | R-EVAL-1 baseline recorded, AND the G-0 probe reaches precision 0.80 |
| R-GRAPH-2 Graph branch in the RRF, beats the baseline on relational questions | R-GRAPH-1 accepted |
| R-REC-1 Paper-to-paper recommendation with reasons | R-GRAPH-1 accepted |
| R-GRAPH-3 Community summaries and global search | At least 5 corpus-level golden questions fail under R-GRAPH-2, AND the corpus is above 200 papers |

## never (in this project, unless a trigger in 00-requirements.md fires)

- User accounts, login, saved history.
- Semantic answer cache.
- LLM-written SQL or Cypher.
- A second datastore (Qdrant, Neo4j, a separate vector DB).
- Fine-tuning the embedder or the LLM.
- Multimodal (figure) retrieval.
- Agentic multi-step planning.
- Serving on the HPC cluster.
- Public redistribution of PDFs or full text.
