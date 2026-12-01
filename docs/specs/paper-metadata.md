# Spec: paper-metadata

```
COMPONENT:     paper-metadata
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/ingest/metadata.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    schema, downloader (imported helpers)
DECISIONS:     D-12, D-14, constraint C-1
```

## Behaviour

1. Input is a list of arXiv IDs taken from the PDF file names in `data/pdf/` (`_` in a file name maps back to `/` for old-style IDs; a version suffix such as `v2` is removed with `normalize_arxiv_id`).
2. The component takes an exclusive `flock` on `/tmp/arxiv_downloader_search.lock` before its first request and holds it until its last request ends. This keeps it serial with `run_search.sh`.
3. It sends one GET to the arXiv API with `id_list=<comma-separated IDs>` and `max_results=<batch size>` per batch of at most 50 IDs, through `fetch_with_backoff`, with at least 3 s between requests.
4. For each Atom entry it extracts: arxiv_id, title (whitespace collapsed), authors (every `atom:author/atom:name`, in order), abstract (`atom:summary`, whitespace collapsed), published date, updated date, categories (every `atom:category/@term`).
5. It computes `pdf_sha256` of the local PDF and upserts one `papers` row per ID (INSERT ... ON CONFLICT (arxiv_id) DO UPDATE).
6. It returns a report: IDs written, IDs not returned by arXiv.
7. It writes before `index` writes for the same arxiv_id (foreign key order).

## Interface

```
fetch_metadata(arxiv_ids: list[str]) -> tuple[list[PaperMeta], list[str]]
    # PaperMeta is a Pydantic model with the papers columns except pdf_sha256 and ingested_at.
    # The second value is the IDs that arXiv did not return.
upsert_papers(conn, metas: list[PaperMeta], pdf_dir: Path) -> int
```

Imports from `api_main.py`: `fetch_with_backoff`, `normalize_arxiv_id`, `ATOM_NS`, `ARXIV_SEARCH_API`.
No HTTP call goes to the running downloader service.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Lock held by a running download | Wait for the lock; do not bypass it | blocks | INFO "waiting for arXiv lock" |
| arXiv returns fewer entries than IDs asked | Write the ones returned; list the rest in the report; do not raise | report `missing` | WARNING per missing ID |
| arXiv returns an error feed entry (title "Error") | Treat as missing for that ID | report `missing` | WARNING with the error text |
| Transient HTTP failure | `fetch_with_backoff` retries; after its maximum, raise `DownloadError` and stop the run | exception | ERROR |
| Atom XML does not parse | Raise and stop the run; no partial writes for that batch | exception | ERROR with the batch IDs |
| PDF file missing for an ID | Skip the ID; report it | report `missing_pdf` | WARNING |

## Out of scope for this component

- Downloading PDFs.
- Citations and author tables (stage 2, graph-build).

## Acceptance

```
QA_ROWS:      S-4, S-5, S-6, A-1
TEST_CMD:     .venv/bin/python -m pytest tests/test_metadata.py
DONE_WHEN:    S-4 to S-6 pass with a saved Atom fixture (no network in tests), and one live run writes 50 papers rows.
```

## Notes for the implementer

- Save one real `id_list` response for 3 IDs as `tests/fixtures/arxiv_idlist.xml` and parse it in tests. Tests never call arXiv.
- Importing `api_main` runs its module code (it creates `data/pdf/` and a FastAPI app). That is harmless here and cheaper than copying the helpers.
