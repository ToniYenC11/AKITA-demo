# Spec: parse-chunk

```
COMPONENT:     parse-chunk
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/ingest/parse.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-ING-1
DEPENDS_ON:    none (reads PDF files)
DECISIONS:     D-1, D-14
```

## Behaviour

1. For one PDF path, load it with `langchain_docling.DoclingLoader(file_path=..., export_type=ExportType.DOC_CHUNKS, chunker=HybridChunker(tokenizer=HuggingFaceTokenizer.from_pretrained(model_name="BAAI/bge-small-en-v1.5", max_tokens=512)))`.
2. Return one LangChain `Document` per chunk, in document order.
3. Each Document's `page_content` is the loader's contextualised chunk text, unchanged.
4. Each Document's metadata holds exactly: `arxiv_id` (from the file name), `chunk_index` (0-based, document order), `heading_text` (the chunk's headings from `dl_meta`, joined with " > "; empty string when there is none).
5. Drop chunks whose `page_content` is empty after stripping whitespace, then renumber `chunk_index` without gaps.
6. When this component lands, delete `extract.py`, and delete `load_data`, `chunk_md`, and `init_db` from `index.py` in the same change (design review finding 3).

## Interface

```
parse_pdf(pdf_path: Path) -> list[Document]
```

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| File is not a readable PDF (corrupt, encrypted, 0 bytes) | Raise `ParseError(arxiv_id, reason)`; the caller records it in the run report and continues with the next PDF | exception | ERROR with arxiv_id |
| PDF parses to zero non-empty chunks | Raise `ParseError(arxiv_id, "no text")` | exception | ERROR |
| File name is not a valid arXiv ID after mapping `_` to `/` | Raise `ParseError(name, "bad id")` | exception | ERROR |
| A chunk has more than 512 tokens (HybridChunker cannot split a table or a long formula) | Keep it; count it in the run report as `oversize`. R-ING-1 (d) fails if any remains, which makes the defect visible | report count | WARNING with arxiv_id and chunk_index |
| Out of memory during Docling conversion | Not caught. The run stops. The report so far is already printed per paper | process exit | OS |

## Out of scope for this component

- Embedding, database writes, metadata.
- OCR tuning, figure extraction, equation images.

## Acceptance

```
QA_ROWS:      S-7, S-8, A-2, A-4
TEST_CMD:     .venv/bin/python -m pytest tests/test_parse.py
DONE_WHEN:    S-7 and S-8 pass on two committed small PDFs (one real, one corrupt); five random chunks from a real run read on their own.
```

## Notes for the implementer

- Verified 2026-09-27 via Context7 /docling-project/docling-langchain: `DOC_CHUNKS` returns "page_content: Chunk text (contextualized); metadata: source, dl_meta".
- Check the exact `HuggingFaceTokenizer.from_pretrained` keyword for the token limit against the installed `docling-core` (2.96.1 in `.venv`) before writing it; the Context7 example shows only `model_name`.
- `langchain-docling` and `transformers` are not in `pyproject.toml` yet (known defect). Put them in an `ingest` extra, because Docling pulls torch and the query API must not.
