# Spec: hybrid-retriever

```
COMPONENT:     hybrid-retriever
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/retrieve/hybrid.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-RET-1, R-EVAL-1
DEPENDS_ON:    schema, index (data present)
DECISIONS:     D-1, D-3, D-4 (ACCEPTED, final), D-5, D-15
```

## Behaviour

1. `HybridRetriever` subclasses `langchain_core.retrievers.BaseRetriever` and implements `_get_relevant_documents(self, query, *, run_manager)`. An async `_aget_relevant_documents` is optional; add it only if query-api needs it.
2. It embeds `query` with the same `fastembed.TextEmbedding("BAAI/bge-small-en-v1.5")` instance the index used, on the CPU.
3. It runs ONE SQL statement inside one transaction, preceded by `SET LOCAL hnsw.ef_search = 100`.
4. The statement has one CTE per branch, each named and commented:
   - `dense`: the top `dense_k` (50) chunks by `embedding <=> :qvec` ascending, with `rank` = 1..n (row_number over that order).
   - `lexical`: the top `lexical_k` (50) chunks where `tsv @@ websearch_to_tsquery('english', :qtext)`, ordered by `ts_rank(tsv, websearch_to_tsquery('english', :qtext))` descending, with `rank` = 1..n.
   - `fused`: `dense UNION ALL lexical`, GROUP BY chunk id, `rrf_score = SUM(1.0 / (:rrf_k + rank))`, plus `MIN(rank) FILTER (WHERE branch = 'dense')` as dense_rank and the same for lex_rank.
   - Final SELECT: join `fused` to `chunks` for the text and metadata, ORDER BY `rrf_score` DESC, then chunk id ASC as the tie-break, LIMIT `fused_k` (30).
5. It never joins the two branches with an inner join. A chunk found by one branch only still gets a score. When the lexical branch returns zero rows, the result is the dense branch alone, in dense order.
6. `mode` selects the branches for evaluation: `"hybrid"` (default, both), `"dense"` (dense CTE only, top `fused_k`), `"lexical"` (lexical CTE only, top `fused_k`). The same statement shape runs in every mode, with the unused branch left out.
7. Each returned `Document` has `page_content` = chunk content and metadata: `chunk_id`, `arxiv_id`, `paper_title`, `heading_text`, `rrf_score`, `dense_rank` (None if absent), `lex_rank` (None if absent).
8. Parameters `dense_k`, `lexical_k`, `rrf_k`, `fused_k`, `ef_search` come from `config.yaml` under `retrieval:`, with the defaults 50, 50, 60, 30, 100.

## Interface

```
class HybridRetriever(BaseRetriever):
    conn_info: str          # psycopg connection string from config
    embedder: TextEmbedding
    mode: Literal["hybrid", "dense", "lexical"] = "hybrid"
    dense_k: int = 50
    lexical_k: int = 50
    rrf_k: int = 60
    fused_k: int = 30
    ef_search: int = 100
    def _get_relevant_documents(self, query: str, *, run_manager) -> list[Document]
```

Bound parameters: `:qvec` (the query vector), `:qtext` (the raw question), and the integers above.

## Facts the implementation relies on

1. `websearch_to_tsquery` never raises a syntax error on raw user input, so AKITA does not escape or pre-process the question.
   The question text is still passed ONLY as a bound parameter. It is never formatted into the SQL string (C-5).
2. `websearch_to_tsquery` joins plain words with AND. A long natural-language question can match zero chunks in the lexical branch. That is expected, and behaviour 5 keeps the dense results.
3. A question made only of stop words ("what is it") gives an empty tsquery with a NOTICE and no error; `tsv @@ <empty>` matches nothing (measured on PostgreSQL 16.15, 2026-09-27).
4. `ts_rank` is not BM25. It has no IDF and no BM25-style saturation or length normalisation. The eval's exact-term questions exist to expose this (D-4 COST).
5. pgvector's HNSW scan returns at most `hnsw.ef_search` rows. The default 40 is below `dense_k` 50, so the SET LOCAL is required (Context7 /pgvector/pgvector).
6. The 'english' parser splits some identifiers (D-4 COST 3). Both sides use the same parser, so the same spelling matches.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Empty or whitespace-only query | Raise `ValueError("empty query")` before any SQL | exception | WARNING |
| Query longer than 2,000 characters | Raise `ValueError("query too long")` (query-api maps it to 422) | exception | WARNING |
| Lexical branch returns 0 rows | Return dense-only results (behaviour 5) | normal return | DEBUG with lex_rows=0 |
| Chunks table empty | Return `[]` | normal return | WARNING "no chunks" |
| Database unreachable | Raise `RetrievalUnavailable("database")` wrapping the psycopg error | exception | ERROR |
| Query contains quotes, semicolons, SQL keywords, or `-` | Treated as text by websearch_to_tsquery; no error; bound parameter | normal return | none |

## Out of scope for this component

- Reranking, prompt building, caching.
- A 'simple'-config tsvector or an OR-joined query. Both are later measured changes under D-4 REVISIT_IF, never part of this spec.
- The stage 2 graph branch. It arrives later as a third named CTE in the same statement (design review finding 4), fused by the same RRF.

## Acceptance

```
QA_ROWS:      S-12, S-13, S-14, S-15, S-16, S-17, A-5, A-6, A-7
TEST_CMD:     .venv/bin/python -m pytest tests/test_hybrid.py
DONE_WHEN:    S-12 to S-17 pass on akita_test with a fixture of at least 60 chunks; A-7 passes on the real corpus.
```

## Notes for the implementer

- Verified 2026-09-27 via Context7 /langchain-ai/langchain-postgres: `PGVector` is deprecated; `PGVectorStore` has a hybrid mode, but it runs two queries and fuses in Python, and it expects its own table layout. That is why this is a custom BaseRetriever over our own SQL (D-4 option b rejected).
- Write the RRF by hand on paper once for 3 chunks across 2 lists before the SQL. S-14 uses exactly that worked example.
- Use a fixture where the expected fused order is neither the dense order nor the lexical order, so a test cannot pass by returning one branch.
