# Spec: index

```
COMPONENT:     index
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/ingest/index.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    schema, paper-metadata, parse-chunk
DECISIONS:     D-5, D-14
```

## Behaviour

1. Input: one paper's `arxiv_id`, its `paper_title`, and its `list[Document]` from parse-chunk.
2. For each Document, compute `content_sha256` = SHA-256 of `arxiv_id + "\n" + str(chunk_index) + "\n" + page_content` (UTF-8).
3. If the set of hashes equals the set already stored for this arxiv_id, write nothing and return 0.
4. Otherwise, in one transaction: delete the paper's existing chunks, embed all new chunks, insert them, commit.
5. The text embedded is `paper_title + "\n" + page_content`, with `fastembed.TextEmbedding("BAAI/bge-small-en-v1.5")` on the CPU. Vectors are stored as returned. The cosine operator `<=>` ignores vector length, so no normalisation step is needed.
6. Return the number of chunks inserted.

## Interface

```
index_paper(conn, arxiv_id: str, paper_title: str, docs: list[Document], embedder: TextEmbedding) -> int
```

The caller (`offline_main.py`) loops over papers, catches `ParseError` per paper, and prints the run report: papers ok, papers failed with reason, chunks written, oversize count.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| No `papers` row for arxiv_id | Foreign-key violation; roll back this paper; the caller records it and continues | exception | ERROR "metadata missing for <id>" |
| Embedding count differs from chunk count | Raise before any write; roll back | exception | ERROR |
| Database connection lost mid-paper | Roll back that paper; stop the run | exception | ERROR |
| `docs` is empty | Raise `ValueError`; parse-chunk should have raised first | exception | ERROR |

## Out of scope for this component

- Parsing, metadata, stage 2 extraction.
- Batching several papers per transaction. One paper per transaction keeps a failure local.

## Acceptance

```
QA_ROWS:      S-9, S-10, S-11, A-1, A-2, A-3
TEST_CMD:     .venv/bin/python -m pytest tests/test_index.py
DONE_WHEN:    A second ingest run over the same PDFs reports 0 chunks written and the chunks row count is unchanged.
```

## Notes for the implementer

- Delete-then-insert per paper (not UPSERT per chunk) is deliberate: a re-chunked paper must not keep stale chunks. Stage 2 rows attached to old chunks cascade away and are re-extracted (D-14).
- The golden set labels relevance by (arxiv_id, text fragment), so re-chunking does not break it.
