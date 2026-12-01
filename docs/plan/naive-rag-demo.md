# Naive RAG demo — plan

Status: ready to build. Written 2026-10-04.
This demo stands alone. It is also the captain's learning guide for the hybrid RAG later.
It does not follow or change any other document in `docs/plan/` or `docs/specs/`.

## 0. Fixed decisions and the facts they rest on

Update 2026-11-30: the LLM and embedder below are the `cpu` profile.
A machine with an NVIDIA GPU uses the `gpu` profile: `qwen3:4b-instruct-2507-q4_K_M` and `qwen3-embedding:0.6b` (1,024 dims), both on Ollama.
`AKITA_DEVICE=cpu|gpu` overrides the detection.
Each profile has its own store under `demo/store/<profile>/`.
See `demo/backend/device.py`.

- Pipeline: naive RAG only. No keyword search, no rank fusion, no reranker, no graph, no query rewriting.
- LLM: `llama3.2:3b` on the local Ollama server (`http://127.0.0.1:11434`). Checked 2026-10-04: Ollama runs, but the model is not pulled yet.
- Embedder: `BAAI/bge-small-en-v1.5` through fastembed, CPU, 384 dimensions. Use `passage_embed` for chunks and `query_embed` for questions (fastembed docs, checked through Context7 on 2026-10-04).
- Storage: a NumPy matrix plus a JSON file on disk, loaded into memory at startup, with brute-force cosine search.
  Reason in one line: Postgres 16 runs here, but it needs a password that no config file holds, and brute-force search over about 10,000 vectors of 384 floats takes milliseconds with no setup.
- PDF text: `pypdfium2` (already installed through docling). Docling is not used here because it is slow on CPU and the demo needs only page text.
- LLM client: plain `httpx` calls to the Ollama REST API (already installed). No LangChain in the demo, so each step stays visible in the code.
- Upload: the browser sends the raw PDF bytes as the request body. This removes the need for `python-multipart`.
- Additive only: the demo adds new files under `demo/`. It does not edit any existing file. It reads `data/pdf/` and never writes to it.
- Seed corpus: `data/pdf/` holds 49 PDFs today (counted 2026-10-04), not 47. The seed script takes all of them.

## 1. Data flow (one line per step)

Ingest (upload or seed):

1. Receive PDF bytes. Reject the file if it does not start with `%PDF-` or is larger than 100 MB (changed from 25 MB on 2026-11-30).
2. Compute `id` = first 12 hex characters of SHA-256 of the bytes. Reject a duplicate `id`.
3. Get the title (updated 2026-10-05): the `title` request field, else the PDF metadata Title if it passes `bad_title()`, else the largest-font text block on page 1, else the first plausible line in the first 10 lines of page 1, else the filename stem. `bad_title()` rejects arXiv stamps, URLs, file names, journal headers, affiliations, and author lists. Measured on the 49 seed PDFs without arXiv: 42 exact and 48 near matches. Fix old titles with `uv run python -m demo.backend.retitle` (dry run; add `--apply` to write).
4. Extract the text of each page with `pypdfium2`.
5. Remove the author block: on page 1, drop all text before the first line that starts with `Abstract` (case-insensitive).
6. Remove the reference list: drop all text from the first line that is only `References` or `Bibliography` to the end of the document.
   Updated 2026-11-30: also `REFERENCE` (singular, capitals only, because `Reference` is a common table header).
   Ignore such a line on a table-of-contents page, where more than half of the lines end in a page number.
7. Scrub author mentions in the remaining text with `scrub_authors()` (see section 4).
8. Track the current section heading line by line (see the heading rule below). Store the heading with each chunk.
9. Split each page into chunks of 1,000 characters with 150 characters of overlap. A chunk never crosses a page boundary.
10. Embed the chunks with `passage_embed`. Normalize each vector to length 1.
11. Append the vectors to `vectors.npy` and the chunk records to `chunks.json`. Write to a temp file, then `os.replace`.

Ask:

12. Receive the question. Embed it with `query_embed`. Normalize it.
13. Compute `vectors @ q`. Walk the chunks from the highest score down and group them by document. Stop when a document number `k + 1` (default `k` is 5) appears.
    Each of the `k` documents keeps its best chunk. The other chunks of these documents fill the rest of a 10-chunk budget (`MAX_PASSAGES`) in score order.
    Updated 2026-11-30: before, several of the `k` sources could be the same paper.
14. Number the documents `[1]` to `[k]`. Under each number, put the title once, then each kept chunk with its section and page, best chunk first.
15. Send the prompt to Ollama `/api/chat` with `stream: true` (updated 2026-10-04; see section 8).
16. Run `scrub_authors()` on the answer.
17. Find the `[n]` markers in the answer. Mark those sources `cited: true`.
18. Return the answer plus the source list. The backend builds the source list from the stored title, section, and page fields only.

Heading rule: a line is a heading if it matches one of these.

- `^\d+(\.\d+)*\.?\s+[A-Z][^.]{2,80}$` (a numbered heading, for example `3.2 Training Setup`)
- `^(Abstract|Introduction|Background|Related Work|Methods?|Methodology|Experiments?|Results|Discussion|Conclusions?|Limitations)\s*$` (case-insensitive)

If no heading is seen before a chunk, `section` is `null`. `page` is always present (1-based).

## 2. Files to create

Backend root: `demo/backend/` (one coding-backend agent).

| Path | Purpose |
|---|---|
| `demo/__init__.py` | Empty. Makes `demo.backend` importable from the repo root. |
| `demo/backend/__init__.py` | Empty. |
| `demo/backend/ingest.py` | PDF bytes to clean chunks: steps 1 to 9, `scrub_authors()`, heading rule. |
| `demo/backend/store.py` | Embed, persist, load, and top-k search over the in-memory matrix: steps 10 to 13. |
| `demo/backend/answer.py` | Prompt, Ollama call, answer scrub, citation markers: steps 14 to 18. |
| `demo/backend/app.py` | FastAPI app with the 4 endpoints in section 3. Mounts `demo/frontend/` at `/`. |
| `demo/backend/seed.py` | Loads every PDF in `data/pdf/` through the same ingest path. Gets titles from the arXiv API. |
| `demo/backend/test_demo.py` | One pytest file. Tests scrub, header and reference removal, heading rule, chunking, marker parsing. No Ollama needed. |
| `demo/store/.gitignore` | Contains `*` and `!.gitignore`. Keeps the generated library out of git. |

Frontend root: `demo/frontend/` (one coding-frontend agent). Plain HTML, CSS, and JavaScript. No build step, no framework.

Update 2026-11-29: the RAIJIN React app replaced this frontend. See `docs/demo/raijin-frontend.md`. The table below is historical.

| Path | Purpose |
|---|---|
| `demo/frontend/index.html` | One page with three panels: Upload, Library, Ask. |
| `demo/frontend/app.js` | Calls the API in section 3. Renders the library list, the answer, and the sources. |
| `demo/frontend/style.css` | Layout and states (loading, error, empty library). |

Generated at run time (not in git): `demo/store/chunks.json`, `demo/store/documents.json`, `demo/store/vectors.npy`.

Seed titles: `seed.py` sends ONE request to `http://export.arxiv.org/api/query?id_list=<ids>&max_results=100` with the arXiv IDs from the filenames.
It reads only `entry/title`. It never reads `entry/author`.
If the request fails, it uses the filename stem as the title and prints a warning.

## 3. HTTP API contract

Base URL: `http://127.0.0.1:5002`. The backend also serves the frontend at `/`, so there is no CORS.
Run one uvicorn worker only. The library lives in process memory.

Error body for every error (FastAPI `HTTPException` with a dict `detail`):

```json
{ "detail": { "code": "NOT_PDF", "message": "The file is not a PDF, or it is damaged. Export the PDF again and upload the new file." } }
```

Pydantic validation errors keep the FastAPI default (`detail` is a list). The frontend shows `detail.message` when it exists, else the text `Request failed (<status>)`.

### `GET /api/health`

`200`:

```json
{ "status": "ok", "documents": 49, "chunks": 6120, "llm": "llama3.2:3b", "llm_ready": true }
```

`llm_ready` is `true` when `GET http://127.0.0.1:11434/api/tags` lists `llama3.2:3b`. This endpoint never fails because Ollama is down.

### `GET /api/documents`

`200`, newest first:

```json
{
  "documents": [
    { "id": "3f9a1c0b7d2e", "title": "Attention Is All You Need", "filename": "1706.03762v7.pdf",
      "pages": 15, "chunks": 64, "added_at": "2026-10-04T09:12:33Z" }
  ]
}
```

There is no author field. There is no author field anywhere in the store.

### `GET /api/documents/{id}/pdf`

Added 2026-11-30, approved by the captain.
`200`: the original PDF bytes, `Content-Type: application/pdf`, `Content-Disposition: inline`.
The server keeps each new PDF in `demo/store/<profile>/pdfs/<id>.pdf`.
For a document without a kept copy, it uses `data/pdf/<filename>`, but only when the SHA-256 `id` of that file matches.
`404` with code `PDF_NOT_FOUND` when the document or its PDF is missing.
The original PDF shows author names. This is the one approved exception to the author rule.
Chat links each source title to `/api/documents/{id}/pdf#page=<page>` in a new tab.

### `POST /api/documents?filename=<name>.pdf&title=<optional>`

Request headers: `Content-Type: application/pdf`. Request body: the raw PDF bytes.
The frontend sends `fetch(url, { method: "POST", headers: {"Content-Type": "application/pdf"}, body: file })`.

`201`: the new document object, same shape as one item in `GET /api/documents`.

| Status | `code` | When |
|---|---|---|
| 400 | `MISSING_FILENAME` | `filename` is absent or empty. |
| 400 | `NOT_PDF` | The body does not start with `%PDF-`, or `pypdfium2` cannot open it. |
| 409 | `DUPLICATE` | A document with the same SHA-256 `id` exists. `message` names its title. |
| 413 | `TOO_LARGE` | The body is larger than 100 MB (104,857,600 bytes). |
| 422 | `NO_TEXT` | Zero chunks after cleaning (for example, a scanned PDF with no text layer). |

The call is synchronous. One paper takes a few seconds on CPU. The frontend shows a busy state until the response arrives.

### `POST /api/ask`

Request:

```json
{ "question": "How does the transformer replace recurrence?", "k": 5 }
```

`question`: 1 to 1,000 characters after trim. `k`: optional integer, 1 to 10, default 5.

`200`:

```json
{
  "answer": "The model uses self-attention instead of recurrence [1]. ...",
  "sources": [
    { "n": 1, "document_id": "3f9a1c0b7d2e", "title": "Attention Is All You Need",
      "section": "3.2 Attention", "page": 4, "score": 0.71, "cited": true,
      "snippet": "An attention function can be described as mapping a query ..." }
  ],
  "model": "llama3.2:3b"
}
```

`sources` holds one entry for each of up to `k` different documents, in rank order. `section`, `page`, `score`, and `snippet` come from the best chunk of the document. `cited` is `true` when `[n]` appears in `answer`.
`snippet` is the first 300 characters of the scrubbed chunk. `section` can be `null`.
The frontend shows cited sources first, as `[n] Title — Section, p. Page`, and hides uncited ones behind a "Show all retrieved" toggle.

| Status | `code` | When |
|---|---|---|
| 400 | `EMPTY_QUESTION` | The question is empty after trim. |
| 400 | `QUESTION_TOO_LONG` | The question is longer than 1,000 characters. |
| 409 | `EMPTY_LIBRARY` | The library holds zero chunks. |
| 503 | `LLM_UNAVAILABLE` | Ollama does not answer, or it reports that the model is not found. `message` says to run `ollama pull llama3.2:3b`. |
| 504 | `LLM_TIMEOUT` | Ollama takes longer than 180 s. |

One answer takes about 10 to 60 s on this CPU [Guessing, not measured]. The frontend disables the Ask button and shows "Thinking..." until the response arrives.

Frontend rule: render every server string with `textContent`, never `innerHTML`. Titles and snippets come from PDFs and are untrusted.

## 4. Answer prompt rules

Ollama call: `POST /api/chat`, `model: "llama3.2:3b"`, `stream: true`, `options: {"temperature": 0.1, "num_ctx": 4096, "num_predict": 180, "num_thread": 12}` (updated 2026-10-04; see section 8).
Set `num_ctx` explicitly. The Ollama default window can truncate 5 chunks plus the rules without an error.

System message (verbatim):

```text
You answer questions about research papers using ONLY the numbered context passages.
Rules:
1. Use only facts from the context. Do not use outside knowledge.
2. After each sentence that uses a passage, add its number in square brackets, for example [2]. Use only numbers that appear in the context.
3. Refer to a paper only by its title. Never write the name of any person: no authors, no "et al.", no researcher names.
4. If the context does not answer the question, reply exactly: "The library does not contain an answer to this question."
5. Keep the answer under 120 words.
```

User message layout:

```text
Context:
[1] Title: <title>
Section: <section or "unknown"> | Page: <page>
<chunk text>
Section: <section or "unknown"> | Page: <page>
<next chunk of the same document>

[2] ...

Question: <question>
```

The prompt never contains an author field, because the store has none.

No-author enforcement, in layers (all five are required):

1. Ingest drops page-1 text before `Abstract`. This removes the author, affiliation, and email block.
2. Ingest drops the reference list. Reference lists are mostly author names.
3. `scrub_authors()` runs on every chunk at ingest and on every answer. It applies these replacements in order:
   - email addresses (`\S+@\S+\.\w+`) become `[email removed]`;
   - `<Capitalized word>( and <Capitalized word>)? et al.` plus an optional `(YYYY)` or `, YYYY` becomes `prior work`;
   - `<Capitalized word> and <Capitalized word> \(\d{4}\)` becomes `prior work`.
4. System rule 3 forbids person names.
5. The backend builds `sources` from `title`, `section`, and `page` only. The model never writes the source list.

Known residual, accepted for the demo: a name in running prose that matches no pattern (for example, "Vaswani's model") can pass through.
The checklist item A-9 tests the common case. A complete fix needs a name list per paper, which this demo does not collect on purpose.

## 5. Dependencies and run commands

Dependencies to add: none.
`fastembed`, `numpy`, `httpx`, `fastapi`, `uvicorn`, and `pypdfium2` are already installed (checked 2026-10-04).
`pypdfium2` arrives through `docling`. If `docling` is ever removed, run `uv add pypdfium2`.
`pytest` runs through `uv run --with pytest`, so `pyproject.toml` does not change.

Run from the repo root, `/home/toni11/RAG_project/AKITA`:

```bash
ollama pull llama3.2:3b                                  # once, about 2 GB
uv sync --extra cpu
uv run python -m demo.backend.seed                       # ingests data/pdf/*.pdf, prints a count
uv run uvicorn demo.backend.app:app --port 5002          # one worker; no --reload during seed
xdg-open http://127.0.0.1:5002/                          # or open the URL in a browser
uv run --with pytest pytest demo/backend -q              # offline tests
```

Memory: this box has about 7 GB RAM. Do not load `qwen3:8b` or `glm-4.7-flash` at the same time. Run `ollama ps` to check.
Port 5001 belongs to the arXiv downloader. The demo uses 5002.

## 6. Acceptance checklist (run by hand)

- [ ] A-1 `ollama list` shows `llama3.2:3b`.
- [ ] A-2 The seed prints `49 documents` (or the count of PDFs in `data/pdf/`, minus duplicates and no-text files, which it names).
- [ ] A-3 `curl -s 127.0.0.1:5002/api/health` returns `"llm_ready": true` and a nonzero `chunks`.
- [ ] A-4 The Library panel lists every seeded paper by a real title, not a filename, when the arXiv request succeeded.
- [ ] A-5 Upload a new PDF. It appears at the top of the Library panel without a page reload.
- [ ] A-6 Upload the same PDF again. The UI shows the `DUPLICATE` message. Upload a `.txt` file renamed to `.pdf`. The UI shows the `NOT_PDF` message.
- [ ] A-7 Ask a question that one seeded paper answers. The answer has `[n]` markers, and each cited source shows title, section (or none), and page.
- [ ] A-8 Ask "What is the boiling point of mercury?". The answer is exactly "The library does not contain an answer to this question.".
- [ ] A-9 Open one seeded PDF and note its first author's surname. Ask a question about that paper. The surname does not appear in the answer or in the sources. Repeat with a question that includes "who wrote".
- [ ] A-10 `grep -ci '"author' demo/store/chunks.json demo/store/documents.json` prints `0` for both files.
- [ ] A-11 Stop Ollama (`sudo systemctl stop ollama` or end the process). Ask a question. The UI shows the `LLM_UNAVAILABLE` message, not a blank page. Start Ollama again.
- [ ] A-12 Restart the backend. The library is still there.
- [ ] A-13 `uv run --with pytest pytest demo/backend -q` passes.
- [ ] A-14 `git status` shows only new files under `demo/` and this plan. No existing file changed.

## 7. How this grows into hybrid RAG

- Keyword search: add a second search function in `store.py` (BM25 over the same chunks, or Postgres full-text search). Ingest does not change.
- Rank fusion: add one function in `store.py` that merges the dense and keyword ranked lists with Reciprocal Rank Fusion (`score = sum 1/(60 + rank)`). Step 13 calls it instead of the dense search.
- Reranker: add one step in `answer.py` between step 13 and step 14. Retrieve about 30 chunks, score each (question, chunk) pair with a cross-encoder, keep the top 5.
- Storage: moving to Postgres plus pgvector changes `store.py` only. `ingest.py`, `answer.py`, the API, and the frontend stay the same.
- The `POST /api/ask` contract does not change in any of these steps, so the frontend needs no edit.

## 8. Performance findings — consider these in your own design

Measured 2026-10-04 on the dev box: Intel i7-1355U (2 performance + 8 efficiency cores, 12 threads), WSL, CPU only, `llama3.2:3b`.

### Where the time goes (one answer, k = 5, 1,000-character chunks)

| Stage | Time | Share |
|---|---|---|
| Embed the question and search | 2.0 s | 2% |
| Load the model (already in memory) | 0.4 s | ~0% |
| Read the prompt: 1,132 tokens at 17.8 tokens/s | 63.7 s | 74% |
| Write the answer: 148 tokens at 7.8 tokens/s | 18.9 s | 22% |
| Total | 86 s | |

Retrieval is not the bottleneck.
On a CPU, the LLM reading the prompt is the bottleneck.
Prompt size is set by `k` × chunk size, so retrieval settings decide latency.

### Levers, ranked by effect

1. Fewer prompt tokens: lower `k`, or smaller chunks. This is the largest lever on a CPU. Smaller chunks need a re-seed.
2. Cap the answer length (`num_predict`, plus a word limit in the prompt).
3. Use all CPU threads (`num_thread`). Measured gain: about 13% (16.9 → 19.2 tokens/s).
4. Stream the answer. The total time stays the same, but the first words appear as soon as the prompt is read.
5. A smaller model (for example `llama3.2:1b`) is about 2–3× faster, but its citations and refusals become less reliable.
6. A GPU removes most of the cost.

### What the demo applied (captain's decision, 2026-10-04)

- Applied: lever 2 (`num_predict: 180`, "under 120 words"), lever 3 (`num_thread: 12`), and lever 4 (streaming).
- Not applied: lever 1 (`k` stays 5, chunks stay 1,000 characters), lever 5, and lever 6.
- Streaming endpoint: `POST /api/ask/stream` returns NDJSON events: `token` (repeated), then `done` (full answer + sources) or `error`. `POST /api/ask` is unchanged.

### Design lessons for the hybrid RAG

- A reranker makes this trade-off better: retrieve wide, rerank, then send only the best 3–5 short passages to the LLM. Precision in the top few passages buys speed.
- Streaming and output filtering conflict. A name can be split across tokens, so filter a buffered window before sending, hold back a short tail, and send the fully filtered answer at the end.
- Measure each stage on the target hardware before tuning. Ollama returns `prompt_eval_duration`, `eval_duration`, and `load_duration` for every call.
- Retrieval quality and latency are linked: every extra passage costs prompt-reading time.

### Results after the changes

Tests: 27 passed (`uv run --with pytest pytest demo/backend -q`).

| Measurement | Result |
|---|---|
| `/api/ask/stream`, fresh question, box quiet | first text at 64.8 s, done at 78.1 s, 33 text pieces (baseline 86 s, no streaming) |
| `/api/ask`, one earlier quiet run | 37.6 s, but probably helped by Ollama's prompt cache; do not quote it |
| `/api/ask` and `/api/ask/stream` while other jobs used Ollama | 67–189 s; one run hit the 180 s timeout |
| Off-topic question (mercury) through the stream | Exact refusal sentence returned |

Honest summary: the answer cap and threads saved about 8 s; prompt reading (about 65 s) is unchanged, because `k` and chunk size did not change.
Streaming does not shorten the total, but the reader sees text about 13 s before the end instead of waiting for all of it.
The biggest remaining lever is lever 1 (fewer prompt tokens).
Ollama serves one answer at a time on this CPU, so two users (or two browser tabs) asking at once roughly double each other's wait.
Re-measure on a quiet box before quoting numbers in the study.

Streaming finding: the first version flushed text only at sentence boundaries, so short answers arrived in one piece at the end.
Fixed (2026-10-04): the buffer is scrubbed first, then cut at the last space before a 60-character held-back tail. A plain word-boundary cut was tested and leaks: it can send "Smith" before "et al. (2020)" arrives.
Lesson for your design: filter-before-send streaming needs a small hold-back window, not sentence buffering, or the stream stops streaming.

### Ingest cost (setting up a new corpus)

Measured on one 13-page paper (70 passages), CPU idle except for Ollama:

| Step | Time |
|---|---|
| Extract text | 0.6 s |
| Clean and split | 0.01 s |
| Embed (bge-small-en-v1.5, fastembed, CPU) | 0.75–1.2 s per passage |

Embedding is almost all of the setup cost; more threads did not help.
Rule of thumb on this laptop: about 1 minute per paper (40–70 passages).
10 papers ≈ 10–15 min, 50 ≈ 45–70 min, 100 ≈ 1.5–2.5 h, 500 ≈ 8–12 h.
A new paper is searchable as soon as its upload finishes; there is no index build and no restart.
Faster options for your design: mains power, a smaller embedding model (about 2× faster, weaker matches, needs a full re-embed), or a GPU for large corpora.

## 9. Using this demo as a reference for the hybrid RAG MVP

Written 2026-10-06.
Use the demo as a reference for the shape of the system: stages, API contracts, streaming events, and progress events.
Do not copy its code.
Several choices in the demo are shortcuts that cap the quality of an MVP.
The captain writes the MVP code.

### What to improve, in order of importance

1. Measure retrieval quality first.
   - The demo measures speed only. Nothing shows whether it finds the right passage.
   - Write 30–50 real questions from the EE corpus, each with its correct passage.
   - Include exact-term questions (part numbers, standards such as "IEEE 519") and paraphrased questions.
   - Measure Recall@k, MRR, and nDCG on the naive pipeline before any change. This is the baseline.

2. Chunk by document structure, not by character count.
   - The demo cuts every 1,000 characters within each page.
   - Its heading regex marks equation lines as sections (for example, "0 B2(t) ··· 0").
   - Split on headings and table boundaries (for example, Docling's structure-aware chunker). Never split a table.
   - Keep the real heading path with each chunk.

3. Embed each passage with its context.
   - The demo embeds the bare passage text (`demo/backend/store.py`, the `embed_passages` call in `ingest_events`).
   - A passage such as "It must not exceed 40 °C" then loses what "it" is.
   - Embed `title + heading path + passage`.

4. Add the keyword branch with care.
   - EE text holds exact terms that meaning search misses: part numbers, standards, symbols.
   - Postgres `websearch_to_tsquery` joins all words with AND. Long natural questions often match zero passages.
   - Decide how to handle that case, and measure it with the exact-term questions from item 1.

5. Fuse, rerank, then send fewer passages.
   - Measured in section 8: reading the prompt takes 74% of answer time. Each extra passage costs about 13 s on the laptop CPU.
   - Retrieve about 30 passages per branch, fuse with RRF (k = 60), rerank with a cross-encoder, and send only the best 3–5 passages to the LLM.
   - The answer gets better and faster.

6. Check refusals and citations in code.
   - The 3B model once wrote "The context does not contain…" instead of the exact refusal sentence.
   - It sometimes put citation markers on separate lines, not after each claim.
   - Check in code that each `[n]` exists in the context. Detect refusals with a loose match. Flag answers that have no valid citation.
   - Test a larger model on the GPU machine and compare it on the question set.

7. Make the author-name rule part of the design.
   - The demo removes names with page-1 cropping, reference-list removal, and a regex. A name in running text can still pass through.
   - Store authors as metadata that never enters the prompt.
   - Decide early how this works with GraphRAG: the planned graph has `authors` and `paper_authors` tables. Authors can be hidden graph structure for recommendations while their names are never displayed.

8. Plan for real data size and real users.
   - Demo shortcuts: brute-force search in memory, all library files rewritten on every upload, one server process.
   - Ollama answers one question at a time. Two users double each other's wait.
   - Use a real index (pgvector HNSW), insert rows instead of rewriting files, and run uploads as background jobs.
   - On the GPU machine, consider vLLM if several people use it at the same time.

9. Budget the ingest time.
   - Measured in section 8: embedding costs about 1 s per passage on the laptop CPU, about 1 minute per paper.
   - Batch the embedding, run large corpora on the GPU machine, and reuse the demo's upload progress events.

### What to keep from the demo

- The API contracts: `POST /api/ask`, the NDJSON stream (`token`, `done`, `error`), and the upload progress events.
- The stage boundaries: ingest → store → retrieve → answer. Section 7 depends on them: adding hybrid search changes `store.py` only.
- Stream filtering: filter the buffered text first, then cut at a word boundary with a held-back tail. Never send raw tokens while you filter.
- Per-stage timing: Ollama returns `prompt_eval_duration` and `eval_duration` for every call. Measure each stage before you tune.

### Build order

Build in the order 1 → 2 → 3 → 4 → 5 → 6, and measure with the question set after each step.
Change one thing at a time, so that each number shows the effect of one change.
