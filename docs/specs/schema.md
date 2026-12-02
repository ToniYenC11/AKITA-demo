# Spec: schema

```
COMPONENT:     schema
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/schema.sql
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-ING-1, R-RET-1
DEPENDS_ON:    none
DECISIONS:     D-3, D-4, D-14, D-19, D-27
```

## Behaviour

1. The script creates the `vector` extension and the tables `index_metadata`, `ingested_documents`, and `chunks` exactly as in the data model (v1) section of `docs/plan/06-architecture.md`.
2. `chunks.tsv` is a STORED generated column: `to_tsvector('english', text)`.
3. The script creates an HNSW index on `chunks.embedding` with `vector_cosine_ops` (`m = 16`, `ef_construction = 128`), a GIN index on `chunks.tsv`, and B-tree indexes on `chunks.parent_id` and `chunks.doc_id`.
4. The script creates a unique index on `ingested_documents.source_path`.
5. The script is idempotent: a second run on the same database succeeds and changes nothing (`IF NOT EXISTS` on every object).
6. Deleting an `ingested_documents` row deletes its `chunks` rows (ON DELETE CASCADE).

## Interface

- Input: none. Run with `psql -d <db> -f akita/schema.sql`.
  `IngestManifest` in `akita/manifest.py` also runs it on connect (`make ingest`), and `tests/conftest.py` runs it on the test database.
- Output: the objects above.
- The regconfig must be the literal `'english'` in the generated column. A parameter or a session default makes the expression non-immutable and the CREATE fails.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| pgvector not installed | CREATE EXTENSION fails; the script stops at the first error (`psql -v ON_ERROR_STOP=1`, or the psycopg exception in `IngestManifest`) | psql exit code 3, or exception | psql stderr, or the caller's log |
| A generated-column expression uses a STABLE function (for example `array_to_string`) | CREATE TABLE fails with "generation expression is not immutable" | psql error | psql stderr |
| Embedding with a dimension other than 1024 inserted | INSERT fails | `expected 1024 dimensions` | caller's log |
| Vectors in the index came from another embedding model | The schema does not detect it. `index_metadata` records the model, and `akita/manifest.py` compares it (see spec index) | none here | none here |

## Out of scope for this component

- Stage 2 tables (graph-build owns them, as a separate additive file).
- The planned `papers` table (spec paper-metadata, planned, not built). It is a separate additive change that references `ingested_documents(doc_id)`.
- A migration tool (Alembic). One idempotent SQL file is enough until a column must change.

## Acceptance

```
QA_ROWS:      S-1, S-2, S-3
TEST_CMD:     .venv/bin/python -m pytest tests/test_schema.py
DONE_WHEN:    S-1 to S-3 pass against the scratch database akita_test.
```

## Notes for the implementer

- `heading_path` is a `TEXT[]` column. It does not feed the generated column, so the STABLE-function limit does not apply to it.
- The tsvector holds the chunk text only. It has no title or heading weights (D-27 item 5: the code is the data model).
- A change of the embedding model or its dimension needs a schema change and a reindex (`make ingest ARGS=--reindex`).
