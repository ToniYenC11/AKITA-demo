# Spec: eval

```
COMPONENT:     eval
OWNER_AGENT:   coding-aiml (review lane; the captain writes the code)
ROOT:          evaluation/run_eval.py, evaluation/golden.yaml
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-EVAL-1, R-RET-1 (a, b, d)
DEPENDS_ON:    hybrid-retriever, rerank
DECISIONS:     D-4, D-14, D-29, constraint C-6
```

## Behaviour

1. `evaluation/golden.yaml` is a YAML list. Each item has these keys (D-29):
   `id` (str), `question` (str), `kind` (optional; `unanswerable` marks a question with no answer in the corpus), `expect_text` (list of str), `expect_doc` (optional), `note` (optional).
   The captain writes every item from the real corpus. `expect_text` is empty for `unanswerable`.
2. A chunk is relevant when its text contains every `expect_text` substring, case-insensitive (`ILIKE`, `resolve_relevant`).
   This survives re-chunking (D-14). A question whose substrings match no chunk is an ingest failure, not a retrieval miss.
3. For each configuration `dense`, `lexical`, `hybrid`, `hybrid+rerank`, the runner calls the real `HybridRetriever` (with `mode`) and, for the last one, `rerank`, over every question whose kind is not `unanswerable` or `global`.
4. It computes with `ranx`: `recall@30`, `mrr@10`, `ndcg@5`. For `hybrid+rerank`, only 5 documents exist, so its Recall@30 equals Recall@5; the report labels this.
5. It also reports: the fraction of questions where the lexical branch returned 0 rows, and, for each `exact_term` question, whether the lexical branch alone had a relevant chunk in its top 50 (run lexical mode once with fused_k = 50 for this).
6. It prints one table and appends one JSON line per configuration to `docs/plan/experiments.jsonl`:
   `{"date": "YYYY-MM-DD", "git_sha": "...", "dirty": bool, "golden_sha256": "...", "config": "...", "n": int, "recall@30": float, "mrr@10": float, "ndcg@5": float, "lex_zero_fraction": float, "note": "..."}`.

## Interface

```
uv run python evaluation/run_eval.py [--note "what changed"]
```

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Golden set has fewer than 30 answerable questions or fewer than 10 exact_term questions | Print the counts and exit 2 before any retrieval | exit 2 | stderr |
| The YAML is not valid or an item misses `id`, `question`, or `expect_text` | Exit 2 naming the item | exit 2 | stderr |
| The `expect_text` substrings match no chunk in the database | Warn with the question id; leave the question out of the means and list it as unindexed (the code does this) | exit 0 | WARNING |
| Database or model unavailable | Exit 1; append nothing | exit 1 | stderr |
| Working tree has uncommitted changes | Run, and record `"dirty": true` | exit 0 | none |

## Out of scope for this component

- Generation quality scoring by an LLM judge. A-9 to A-11 are judged by a person.
- Hyper-parameter search.

## Acceptance

```
QA_ROWS:      S-25, S-26, S-27, A-12, A-13, A-5, A-6, A-8
TEST_CMD:     .venv/bin/python -m pytest tests/test_eval.py
DONE_WHEN:    The baseline lines for all four configurations exist in experiments.jsonl, and a second run on the same commit prints identical numbers.
```

## Notes for the implementer

- Write the first 10 questions before SL-1 starts (AS-2 assumption test). Include arXiv IDs, hyphenated method names, acronyms, dataset names, and version strings.
- Add at least 10 `relational` questions (two or more papers, or a shared method) now. They are the subset GraphRAG must win on later (R-GRAPH-2).
- The knowledge gate for this slice: state what Recall@30, MRR@10, and nDCG@5 each hide, without notes.
