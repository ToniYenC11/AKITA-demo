# Spec: hybrid-retriever

```
COMPONENT:     hybrid-retriever
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/retrieval.py, akita/fusion.py
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-RET-1, R-EVAL-1
DEPENDS_ON:    schema, index (data present)
DECISIONS:     D-3, D-4 (ACCEPTED, final), D-15, D-19, D-23, D-27
```

## Behaviour

1. `prepare_connection(conn)` registers the pgvector type adapters and checks `index_metadata` against the current embedder. It runs once per connection, before any search.
2. The caller embeds the question with `embed_query` (`Qwen/Qwen3-Embedding-0.6B`, the same model the index used, with the model's query prompt).
3. Two separate searches run, each as its own SQL statement with bound parameters:
   - `search_dense`: in one transaction, `set_config('hnsw.ef_search', ef_search, true)`, then the top `retrieve_k` chunks by `embedding <=> :qvec` ascending. Score = 1 - cosine distance. Rank = 1..n.
   - `search_sparse`: the top `retrieve_k` chunks where `tsv @@ websearch_to_tsquery('english', :qtext)`, ordered by `ts_rank_cd(tsv, websearch_to_tsquery('english', :qtext))` descending. Rank = 1..n.
4. `reciprocal_rank_fusion([dense, sparse], limit=fuse_k, k=rrf_k)` fuses the two lists in Python (`akita/fusion.py`).
   Each chunk scores `SUM(1 / (rrf_k + rank))` over the lists that hold it.
   The fused list is ordered by score descending, and ties keep the first-seen order (dense list first).
5. It never requires a chunk in both lists. A chunk found by one list only still gets a score. When the sparse list is empty, the result is the dense list alone, in dense order.
6. The eval measures dense-only and lexical-only by calling `search_dense` and `search_sparse` directly.
7. Each fused item is a `FusedCandidate`: `chunk_id`, `text`, `score` (RRF), `rank` (1-based), `sources` (the lists that found it).
8. Parameters (D-23), from `QueryConfig` in `akita/query.py`:
   `retrieve_k` 100 (one value for both dense and sparse), `ef_search` 200 (must be at least `retrieve_k`), `rrf_k` 60, `fuse_k` 30.
   The code still holds the old values (`retrieve_k` 50, `ef_search` 100, `fuse_k` 50).
   The author must apply D-23.

## Interface

```
prepare_connection(conn: psycopg.Connection) -> None
search_dense(conn, query_vector: list[float], limit: int, ef_search: int) -> list[Candidate]
search_sparse(conn, question: str, limit: int) -> list[Candidate]
reciprocal_rank_fusion(lists: list[list[Candidate]], limit: int, k: int) -> list[FusedCandidate]

Candidate:      chunk_id: str, text: str, score: float, rank: int, source: "dense" | "sparse"
FusedCandidate: chunk_id: str, text: str, score: float, rank: int, sources: tuple[str, ...]
```

Bound parameters: the query vector, the raw question, and the integers above.

## Facts the implementation relies on

1. `websearch_to_tsquery` never raises a syntax error on raw user input, so AKITA does not escape or pre-process the question.
   The question text is still passed ONLY as a bound parameter. It is never formatted into the SQL string (C-5).
2. `websearch_to_tsquery` joins plain words with AND. A long natural-language question can match zero chunks in the sparse search. That is expected, and behaviour 5 keeps the dense results.
3. A question made only of stop words ("what is it") gives an empty tsquery with a NOTICE and no error; `tsv @@ <empty>` matches nothing (measured on PostgreSQL 16.15, 2026-09-27).
4. `ts_rank_cd` is not BM25. It has no IDF and no BM25-style saturation or length normalisation. The eval's exact-term questions exist to expose this (D-4 COST).
5. pgvector's HNSW scan returns at most `hnsw.ef_search` rows. The default 40 is below `retrieve_k`, so the transaction-local setting is required (Context7 /pgvector/pgvector).
6. The 'english' parser splits some identifiers (D-4 COST 3). Both sides use the same parser, so the same spelling matches.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Empty or whitespace-only query | Target: raise `ValueError("empty query")` before any SQL. The code does not check it yet | exception | WARNING |
| Query longer than 2,000 characters | Target: raise `ValueError("query too long")` (query-api maps it to 422). The code does not check it yet | exception | WARNING |
| Sparse search returns 0 rows | Return dense-only results (behaviour 5) | normal return | DEBUG with the row count |
| Chunks table empty | Return `[]` | normal return | DEBUG with the row count |
| Index built with another embedder | `prepare_connection` raises `IndexMismatchError` | exception | none in retrieval |
| Database unreachable | Target: raise `RetrievalUnavailable("database")` wrapping the psycopg error. The code lets the psycopg error pass | exception | ERROR |
| Query contains quotes, semicolons, SQL keywords, or `-` | Treated as text by websearch_to_tsquery; no error; bound parameter | normal return | none |

## Out of scope for this component

- Reranking, prompt building, caching.
- A 'simple'-config tsvector or an OR-joined query. Both are later measured changes under D-4 REVISIT_IF, never part of this spec.
- The stage 2 graph branch. It arrives later as a third ranked list in the same `reciprocal_rank_fusion` call, fused by the same RRF.

## Acceptance

```
QA_ROWS:      S-12, S-13, S-14, S-15, S-16, S-17, A-5, A-6, A-7
TEST_CMD:     .venv/bin/python -m pytest tests/test_hybrid.py
DONE_WHEN:    S-12 to S-17 pass on akita_test with a fixture of at least 60 chunks; A-7 passes on the real corpus.
```

## Notes for the implementer

- Write the RRF by hand on paper once for 3 chunks across 2 lists before the code. S-14 uses exactly that worked example.
- Use a fixture where the expected fused order is neither the dense order nor the lexical order, so a test cannot pass by returning one list.
