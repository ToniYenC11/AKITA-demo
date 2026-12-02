# Spec: parse-chunk

```
COMPONENT:     parse-chunk
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/ingest.py, akita/chunking.py
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    none (reads PDF files)
DECISIONS:     D-14, D-19, D-27
```

## Behaviour

1. `build_converter()` makes one Docling `DocumentConverter` per run: OCR off, formula enrichment on, one page per batch.
2. `load_doc(pdf_path, converter)` parses one PDF into a `DoclingDocument`.
3. `pdf_id(pdf_path)` returns the SHA-256 hex digest of the file bytes. This value is the `doc_id`.
4. `build_chunks(doc, doc_id)` runs Docling's `HybridChunker` with the Hugging Face tokenizer of `Qwen/Qwen3-Embedding-0.6B` (the embedder) and `max_tokens` 512 (`MAX_CHUNK_TOKENS`), with `merge_peers` on.
5. It yields one `Chunk` per kept chunk, in document order, with these fields:
   - `chunk_id`: `<doc_id>:<index>`, where index is the chunker's position, zero-padded to 5 digits.
   - `doc_id`: the PDF hash.
   - `parent_id`: the ID of the enclosing section, shared by sibling chunks; a chunk with no heading is its own parent.
   - `text`: the cleaned chunk text, which citations show.
   - `embed_text`: the heading-prefixed (contextualised) text, which only the embedder reads.
   - `heading_path`: the section headings from the document root to the chunk.
   - `page_no`: the first page of the chunk, or None.
6. It drops chunks under a References, Bibliography, or Acknowledgements heading, and chunks shorter than 120 characters after cleaning.
   The chunk IDs keep the chunker's index, so a dropped chunk leaves a gap.

## Interface

```
build_converter(num_threads: int = 4) -> DocumentConverter
load_doc(pdf_path: Path, converter: DocumentConverter) -> DoclingDocument
pdf_id(pdf_path: Path) -> str
build_chunks(doc: DoclingDocument, doc_id: str) -> Iterator[Chunk]
```

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| File cannot be read | Raise `IngestError("HASH_FAILED", ...)`; the caller logs it and continues with the next PDF | exception | ERROR with the path |
| File suffix is not `.pdf` | Raise `IngestError("NOT_PDF", ...)` | exception | ERROR |
| Docling conversion fails (corrupt, encrypted, 0 bytes) | Raise `IngestError("CONVERSION_FAILED", ...)`; the caller logs it and continues | exception | ERROR with the trace |
| Tokenizer cannot load | Raise `ValueError` | exception | CRITICAL |
| PDF gives fewer than 3 chunks (for example a scanned PDF, because OCR is off) | Keep the chunks and warn (pipeline) | none | WARNING "possible scanned PDF" |
| A chunk has more than 512 tokens (HybridChunker cannot split a table or a long formula) | Target: keep it and count it in the run report as `oversize`, so R-ING-1 (d) shows the defect. The code does not count it yet | report count | WARNING with doc_id and chunk_id |
| Out of memory during Docling conversion | Not caught. The run stops. Documents already committed stay | process exit | OS |

## Security requirements (targets)

| ID | Severity | Requirement | Error case or acceptance | QA row |
|---|---|---|---|---|
| SEC-3 | [high] | Untrusted PDFs are parsed in a separate worker process with a time limit, a memory limit, and a maximum page count. Encrypted PDFs are rejected. The demo parses uploads with pypdfium2 (a C library) inside the API process with none of these limits. The akita ingest runs as a separate script, but it has no limits either. | Over the page cap: `IngestError("TOO_MANY_PAGES")`. Over the time limit: the worker is killed and the document fails with `IngestError("PARSE_TIMEOUT")`. Encrypted: `IngestError("ENCRYPTED")`. In each case the run continues with the next PDF | S-36 |
| SEC-9 | [low] | `doc_id` is the full 64-character SHA-256 hex digest. Never truncate it. The demo truncates it to 12 hex characters (48 bits), so a collision takes about 2^24 tries and can block a paper as a duplicate. `akita/ingest.py` already uses the full digest. | `pdf_id` returns 64 hex characters | S-37 |
| SEC-15 | [info] | Check that the file starts with `%PDF-` before parsing, as the demo does. `akita/ingest.py` checks only the suffix. | A text file renamed to `.pdf`: `IngestError("NOT_PDF")` before Docling runs | S-37 |

## Out of scope for this component

- Embedding, database writes, metadata.
- OCR tuning, figure extraction, equation images.

## Acceptance

```
QA_ROWS:      S-7, S-8, S-36, S-37, A-2, A-4
TEST_CMD:     .venv/bin/python -m pytest tests/test_parse.py
DONE_WHEN:    S-7 and S-8 pass on two committed small PDFs (one real, one corrupt); five random chunks from a real run read on their own.
```

## Notes for the implementer

- The chunker tokenizer must be the embedder's tokenizer. A chunk longer than the embedder's window is cut at embed time and becomes hard to find.
- `chunk_id` sorts in document order inside one document. Context assembly (`akita/context.py`) relies on that order.
