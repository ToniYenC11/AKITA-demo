# Spec: rerank

```
COMPONENT:     rerank
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/reranking.py
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-RET-1 (d)
DEPENDS_ON:    hybrid-retriever (input shape)
DECISIONS:     D-19, D-23, D-27, D-28
```

## Behaviour

1. `rerank(query, docs, top_n=5)` scores each (query, chunk text) pair with the sentence-transformers `CrossEncoder` `Qwen/Qwen3-Reranker-0.6B`.
   The model runs in bf16 on the GPU (Tier 1) and in float32 on the CPU (Tier 0) (D-19).
   The score is log-odds of relevance: logit("yes") minus logit("no").
2. It returns the `top_n` docs with the highest scores, highest first, ties broken by the input order.
3. It adds the rerank score and the rerank rank (1-based) to each returned doc and keeps every existing field.
4. The model loads once per process and is reused.
5. Pairs go to the model in batches of `rerank_batch_size` from `QueryConfig` (default 4, D-28).
   Raise it only if the measured VRAM allows it (D-23 FORMULAS step 8).
   `MAX_PAIR_LENGTH` is 1024 tokens, so the longest pair (about 880 tokens) is never cut.

## Interface

```
rerank(query: str, docs: list[FusedCandidate], top_n: int = 5, batch_size: int = 4) -> list[RerankedCandidate]
```

`FusedCandidate` and `RerankedCandidate` are the dataclasses in `akita/fusion.py` and `akita/reranking.py` (D-28).

`top_n` comes from `context_k` in `QueryConfig` (`akita/query.py`), default 5.
`batch_size` comes from `rerank_batch_size` in `QueryConfig`, default 4 (D-28).
The code is `rerank(question, candidates, limit, batch_size)` with the default batch size 16, and `QueryConfig` has no `rerank_batch_size`.
The author must rename the parameters and add `rerank_batch_size` to `QueryConfig` (D-28).

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| `docs` is empty | Return `[]` without calling the model | normal return | none |
| Fewer than `top_n` docs | Return all of them, sorted | normal return | none |
| Model files missing and no network | Raise at load time, at process start, not per query | exception | ERROR |
| A score is NaN | Raise `ValueError`; do not return an unordered list | exception | ERROR |

## Out of scope for this component

- Batching across queries, score thresholds (`min_rerank_score` belongs to the query orchestration in `akita/query.py`).

## Acceptance

```
QA_ROWS:      S-18, A-8
TEST_CMD:     .venv/bin/python -m pytest tests/test_rerank.py
DONE_WHEN:    S-18 passes; the eval shows nDCG@5 after rerank above the fused nDCG@5, with Recall@30 unchanged.
```

## Notes for the implementer

- If nDCG@5 does not rise, the reranker is probably not wired in (old learning guide Phase 5 rule). Log the top 5 before and after once, by hand.
- Time 20 reranks on the deploy GPU at the chosen batch and record p50 and p95 in experiments.jsonl (D-23 MEASURE: R and a).
