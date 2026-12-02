# Spec: index

```
COMPONENT:     index
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/pipeline.py, akita/embedding.py, akita/storage.py, akita/manifest.py
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    schema, parse-chunk
DECISIONS:     D-14, D-19, D-27
```

## Behaviour

Per document (`ingest_document`):

1. Input: one PDF path, the corpus root, the shared converter, and the open `IngestManifest`.
2. Compute `doc_id` with `pdf_id`. If `ingested_documents` already holds that `doc_id` and `force` is off, write no chunks and return 0.
   If the stored path differs and the old file is gone, update the stored path (a renamed file keeps its hash).
3. Otherwise parse and chunk with parse-chunk.
4. Embed each chunk's `embed_text` with sentence-transformers `Qwen/Qwen3-Embedding-0.6B` (`encode_document`, unit vectors, 1024 dims).
   The model runs in bf16 on CUDA and in float32 on the CPU. It loads once per process.
5. `upsert_document` writes in one transaction: delete any other `ingested_documents` row with the same `source_path`, upsert this document's row, delete its old chunks, insert the new chunks.
6. Return the number of chunks written.

Per run (`scripts/offline_ingest.py`, run by `make ingest`):

7. It walks `--data-root` (default `./data`) recursively with `corpus.iter_pdfs`, in sorted path order.
8. Before any document, it compares `index_metadata` with the current embedder (model ID and dimension).
   On a mismatch it stops with exit code 2, unless `--reindex` is given.
9. After the loop, it deletes documents whose source file is gone (`manifest.prune`).
   It refuses to delete more than 20% of the documents unless `--force-prune` is given.
10. It writes `index_metadata` only after a run with no failures.
11. It logs the totals: processed, skipped, failed, chunks. The exit code is 1 if any document failed, else 0.

## Interface

```
ingest_document(pdf_path: Path, data_root: Path, converter: DocumentConverter, manifest: IngestManifest, force: bool = False, dry_run: bool = False) -> int
embed_chunks(chunks: list[Chunk]) -> list[list[float]]
embed_query(question: str) -> list[float]
upsert_document(conn, doc_id: str, source_path: str, chunks: list[Chunk], embeddings: list[list[float]]) -> int
```

`--dry-run` parses and chunks only.
Nothing is embedded, stored, or recorded.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| `IngestError` from parse-chunk | The script counts the document as failed and continues; the document keeps its old chunks | exception, caught per document | ERROR "Ingest failed" |
| Embedding count differs from chunk count | Raise `ValueError` before any write | exception | none in storage; the caller's log |
| Database connection lost mid-document | The transaction rolls back that document; the run stops | exception | traceback |
| Index built with another embedder | Exit 2 before any document, unless `--reindex` | exit code 2 | CRITICAL "Index model mismatch" |
| Prune would delete more than 20% of documents | Nothing is deleted; the run counts as failed | exit code 1 | ERROR "Prune refused" |

## Out of scope for this component

- Parsing, metadata, stage 2 extraction.
- Batching several documents per transaction. One document per transaction keeps a failure local.

## Acceptance

```
QA_ROWS:      S-9, S-10, S-11, A-1, A-2, A-3
TEST_CMD:     .venv/bin/python -m pytest tests/test_index.py
DONE_WHEN:    A second ingest run over the same PDFs reports 0 chunks written and the chunks row count is unchanged.
```

## Notes for the implementer

- Delete-then-insert per document (not UPSERT per chunk) is deliberate: a re-chunked document must not keep stale chunks. Stage 2 rows attached to old chunks cascade away and are re-extracted (D-14).
- The skip test is the PDF hash, not a chunk hash. A changed chunker or embedder needs `--reindex`.
- The golden set labels relevance by text fragment (`expect_text` in `evaluation/golden.yaml`), so re-chunking does not break it.
