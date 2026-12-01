# Spec: schema

```
COMPONENT:     schema
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/ingest/init_db.sql
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-ING-1, R-RET-1
DEPENDS_ON:    none
DECISIONS:     D-3, D-4, D-14
```

## Behaviour

1. The script creates the `vector` extension, the `papers` table, and the `chunks` table exactly as in the data model (v1) section of `docs/plan/06-architecture.md`.
2. `chunks.tsv` is a STORED generated column: `setweight(to_tsvector('english', paper_title), 'A') || setweight(to_tsvector('english', heading_text), 'B') || setweight(to_tsvector('english', content), 'C')`.
3. The script creates an HNSW index on `chunks.embedding` with `vector_cosine_ops` and a GIN index on `chunks.tsv`.
4. The script is idempotent: a second run on the same database succeeds and changes nothing (`IF NOT EXISTS` on every object).
5. Deleting a `papers` row deletes its `chunks` rows (ON DELETE CASCADE).

## Interface

- Input: none. Run with `psql -d <db> -f src/akita/ingest/init_db.sql`, or from `scripts/setup.sh`.
- Output: the objects above.
- The regconfig must be the literal `'english'` in the generated column. A parameter or a session default makes the expression non-immutable and the CREATE fails.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| pgvector not installed | CREATE EXTENSION fails; the script stops at the first error (`psql -v ON_ERROR_STOP=1`) | psql exit code 3 | psql stderr |
| Old broken `documents` table exists from the previous script | The script does not touch it. The captain drops it by hand once (`DROP TABLE documents`) | none | none |
| A generated-column expression uses a STABLE function (for example `array_to_string`) | CREATE TABLE fails with "generation expression is not immutable" | psql error | psql stderr |
| Embedding with a dimension other than 384 inserted | INSERT fails | `expected 384 dimensions` | caller's log |

## Out of scope for this component

- Stage 2 tables (graph-build owns them, as a separate additive file).
- A migration tool (Alembic). One idempotent SQL file is enough until a column must change.

## Acceptance

```
QA_ROWS:      S-1, S-2, S-3
TEST_CMD:     .venv/bin/python -m pytest tests/test_schema.py
DONE_WHEN:    S-1 to S-3 pass against the scratch database akita_test.
```

## Notes for the implementer

- The known bugs in the current file (duplicate `embedding` column, `TIMESTAMPZ`, `VECTOR(1536)`) disappear because the file is rewritten to the new model.
- Store `heading_text` as one TEXT column. `array_to_string` and `concat_ws` are STABLE in PostgreSQL 16 (measured on this box, D-4), so a TEXT[] heading path cannot feed the generated column.
- `paper_title` is duplicated into `chunks` for the same reason: a generated column cannot read `papers`.
- `pyproject.toml` package discovery must point at `src` (`where = ["src"]`) before tests can import `akita`. This is a known defect in the current file.
