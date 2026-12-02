# Spec: paper-metadata

```
COMPONENT:     paper-metadata
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/metadata.py (planned, not built)
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    schema, index, downloader (imported helpers)
DECISIONS:     D-12, D-14, D-27, constraint C-1
```

## Behaviour

1. Input is a list of arXiv IDs taken from the PDF file names in `data/pdf/` (`_` in a file name maps back to `/` for old-style IDs; a version suffix such as `v2` is removed with `normalize_arxiv_id`).
2. The component takes an exclusive `flock` on `/tmp/arxiv_downloader_search.lock` before its first request and holds it until its last request ends. This keeps it serial with `run_search.sh`.
3. It sends one GET to the arXiv API with `id_list=<comma-separated IDs>` and `max_results=<batch size>` per batch of at most 50 IDs, through `fetch_with_backoff`, with at least 3 s between requests.
4. For each Atom entry it extracts: arxiv_id, title (whitespace collapsed), authors (every `atom:author/atom:name`, in order), abstract (`atom:summary`, whitespace collapsed), published date, updated date, categories (every `atom:category/@term`).
5. It computes the `doc_id` of the local PDF with `akita.ingest.pdf_id` and upserts one `papers` row per ID (INSERT ... ON CONFLICT (arxiv_id) DO UPDATE).
   `papers` is a planned table (not built): `arxiv_id` is its key, and `papers.doc_id` references `ingested_documents(doc_id)` ON DELETE CASCADE.
   `arxiv_id` is a planned field only.
   No code table holds it yet.
6. It returns a report: IDs written, IDs not returned by arXiv.
7. It writes after `index` wrote the `ingested_documents` row for the same PDF (foreign key order).

## Interface

```
fetch_metadata(arxiv_ids: list[str]) -> tuple[list[PaperMeta], list[str]]
    # PaperMeta is a Pydantic model with the papers columns except doc_id and ingested_at.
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
| No `ingested_documents` row for the PDF's `doc_id` | Skip the ID; report it; run `make ingest` first | report `not_indexed` | WARNING |

## Security requirements (targets; no code meets them yet)

paper-metadata imports its HTTP and Atom helpers from the downloader (`api_main.py`), so these requirements apply to both.

| ID | Severity | Requirement | Error case or acceptance | QA row |
|---|---|---|---|---|
| SEC-13 | [low] | Call the arXiv API over https, not http (`ARXIV_SEARCH_API` is `http://export.arxiv.org/api/query` today). Parse the Atom reply with `defusedxml`, not `xml.etree`. Before the downloader writes a PDF, check that the bytes start with `%PDF-` and stay under the size cap (KD-10 in PROJECT.json). | An Atom fixture with an entity-expansion bomb raises a parse error and writes nothing. A download that does not start with `%PDF-`, or that passes the cap, is not written | S-40 |
| SEC-15 | [info] | Keep the arXiv ID check: `normalize_arxiv_id` and the ID regex run before any download path is built. | An ID with `..`, or an ID that fails the regex, is rejected before any path is built | S-40 |

## Out of scope for this component

- Downloading PDFs.
- Citations and author tables (stage 2, graph-build).

## Acceptance

```
QA_ROWS:      S-4, S-5, S-6, S-40, A-1
TEST_CMD:     .venv/bin/python -m pytest tests/test_metadata.py
DONE_WHEN:    S-4 to S-6 pass with a saved Atom fixture (no network in tests), and one live run writes 50 papers rows.
```

## Notes for the implementer

- Save one real `id_list` response for 3 IDs as `tests/fixtures/arxiv_idlist.xml` and parse it in tests. Tests never call arXiv.
- Importing `api_main` runs its module code (it creates `data/pdf/` and a FastAPI app). That is harmless here and cheaper than copying the helpers.
