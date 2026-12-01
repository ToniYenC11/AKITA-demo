# Spec: rerank

```
COMPONENT:     rerank
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/retrieve/rerank.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-RET-1 (d)
DEPENDS_ON:    hybrid-retriever (input shape)
DECISIONS:     D-5, D-6
```

## Behaviour

1. `rerank(query, docs, top_n=5)` scores each (query, `page_content`) pair with `fastembed.rerank.cross_encoder.TextCrossEncoder("BAAI/bge-reranker-base")` on the CPU.
2. It returns the `top_n` Documents with the highest scores, highest first, ties broken by the input order.
3. It adds `rerank_score` and `rerank_rank` (1-based) to each returned Document's metadata and keeps every existing key.
4. The model loads once per process and is reused.
5. In the chain it is wrapped with `RunnableLambda`.

## Interface

```
rerank(query: str, docs: list[Document], top_n: int = 5) -> list[Document]
```

`top_n` comes from `config.yaml` `retrieval.rerank_top_n` (default 5).

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| `docs` is empty | Return `[]` without calling the model | normal return | none |
| Fewer than `top_n` docs | Return all of them, sorted | normal return | none |
| Model files missing and no network | Raise at load time, at process start, not per query | exception | ERROR |
| A score is NaN | Raise `ValueError`; do not return an unordered list | exception | ERROR |

## Out of scope for this component

- GPU execution (D-5), batching across queries, score thresholds.

## Acceptance

```
QA_ROWS:      S-18, A-8
TEST_CMD:     .venv/bin/python -m pytest tests/test_rerank.py
DONE_WHEN:    S-18 passes; the eval shows nDCG@5 after rerank above the fused nDCG@5, with Recall@30 unchanged.
```

## Notes for the implementer

- If nDCG@5 does not rise, the reranker is probably not wired in (old learning guide Phase 5 rule). Log the top 5 before and after once, by hand.
- Time 20 reranks on the dev box and record p50 and p95 in experiments.jsonl (AS-5 assumption, D-5 REVISIT_IF).
