# Known bugs, vulnerabilities, and design risks

Written 2026-11-30, from the naive RAG demo (`demo/`) and its first client trial.
Read this file before you design the production AKITA system.
Each item says what is wrong, where it is, what proves it, its status, and what production must do.

Status values:

- Open: the demo still has the problem.
- Fixed: a commit in this repository removed the problem. The commit is named.
- Accepted: the demo keeps the problem on purpose. Production must not keep it.

## Summary

| ID | Severity | Title | Status |
|---|---|---|---|
| SEC-1 | Critical | The backend API has no authentication | Open |
| SEC-2 | Critical | Thesis front matter puts real names into the library | Open |
| SEC-3 | High | The PDF endpoint serves whole originals with personal data | Accepted |
| SEC-4 | High | Login is a browser mock with plain-text credentials | Accepted |
| SEC-5 | Medium | Uploads load the whole body into memory, with no rate limit | Open |
| SEC-6 | Medium | PDF text goes into the prompt without isolation | Open |
| SEC-7 | Low | Repository history and data handling | Mitigated |
| DATA-1 | Critical | Two writers on one library lost uploads | Fixed in `66881ab` |
| DATA-2 | High | The file lock is not safe on NFS | Open |
| DATA-3 | Medium | The store rewrites every file on each upload | Accepted |
| DATA-4 | Medium | Search can read a half-swapped library | Open |
| DATA-5 | Medium | Each device profile has its own library | Accepted |
| DATA-6 | Low | Orphan and missing kept PDFs | Open |
| ING-1 | High | Reference-list cut dropped whole theses | Fixed in `66881ab` |
| ING-2 | High | Seed missed `.PDF` files and lost all arXiv titles | Fixed in `66881ab` |
| ING-3 | Medium | Damaged and large client PDFs | Partly fixed in `66881ab` |
| ING-4 | Medium | Bad titles and bad section names | Open |
| ING-5 | Medium | Scanned PDFs are rejected | Open |
| ING-6 | Low | Seed and upload apply different rules | Open |
| RAG-1 | Medium | The small CPU model often cites nothing | Mitigated |
| RAG-2 | Medium | Prompt budget rests on an estimate | Open |
| RAG-3 | Low | A closed browser does not stop the model | Open |
| OPS-1 | High | Uploads are slow and block the client | Open |
| OPS-2 | Medium | Network and cache faults hang the first question | Partly fixed in `88ac3f9` |
| OPS-3 | Medium | Small GPUs crash the GPU profile | Open |
| OPS-4 | Low | Development machine faults | Open |
| UI-1 | Medium | Upload takes one file at a time | Open |
| UI-2 | Low | Mock screens and layout defects | Open |

## Security and privacy

### SEC-1: The backend API has no authentication

Severity: Critical. Status: Open.

Where: `demo/backend/app.py`.
Every endpoint is open.
Anyone who can reach the server port can list all studies (`GET /api/documents`), download every original PDF (`GET /api/documents/{id}/pdf`), upload files (`POST /api/documents`), and use the language model (`POST /api/ask`).
The library now holds proprietary client studies.
The demo is safe only while uvicorn listens on `127.0.0.1` and users connect through `ssh -L`.
The project plan (SL-0 in `docs/plan/STATE.json`) puts the server behind a Cloudflare tunnel, which would expose all of this.

Production must:

- Authenticate every API request on the server, not in the browser.
- Give roles: only an admin uploads, and only signed-in users read studies and PDFs.
- Log each PDF download and each upload with the user and the time.

### SEC-2: Thesis front matter puts real names into the library

Severity: Critical. Status: Open.

Where: `clean_pages()` in `demo/backend/ingest.py`.
The demo rule says that no author name may enter the store, the API JSON, the answers, or the UI.
The ingest step removes only the text before the first `Abstract` line on page 1, and `scrub_authors()` catches only email addresses and "et al." patterns.
That works for arXiv papers.
It fails for theses, which have a title page, an approval sheet, acknowledgments, and often a researcher's profile.
Evidence (2026-11-30): 87 of the 88 readable client theses keep a chunk with approval sheet, acknowledgment, adviser, panel, or profile text.
Example: `1 - MANUSCRIPT.pdf` keeps its "APPROVAL SHEET" on page 2.
These chunks can show in snippets and can reach the language model, which can repeat the names.
RA 10173 (the Data Privacy Act) counts names as personal information.
This is a flag for the adviser and the data protection officer, not legal advice.

Production must:

- Detect and drop front matter (title page, approval sheet, acknowledgments, dedication) and back matter (researcher's profile, curriculum vitae) by structure, for example with Docling layout labels, not by one keyword.
- Run a named-entity filter for person names on every chunk before it is stored.
- Add a test corpus of real theses and a check that fails when a person name reaches the store.

### SEC-3: The PDF endpoint serves whole originals with personal data

Severity: High. Status: Accepted (approved by the captain on 2026-11-30 for the demo).

Where: `document_pdf()` in `demo/backend/app.py`.
Chat opens the original PDF of each source in a new tab.
The original shows its authors, and client theses also hold approval sheets, signatures, photos, and researcher profiles.
This is the one approved exception to the no-author rule.

Production must:

- Decide with the adviser and the client who may open originals.
- Serve originals only to authenticated users with that right (see SEC-1).
- Consider a redacted copy for general users.

### SEC-4: Login is a browser mock with plain-text credentials

Severity: High. Status: Accepted (demo only).

Where: `demo/frontend/src/data/mockDatabase.ts`, `demo/frontend/src/lib/mockServer.ts`, `demo/frontend/src/components/LoginForm.tsx`.
The login runs only in the browser and makes no network call.
The mock users are in the JavaScript bundle in plain text, in a field named `passwordHash`.
The login screen prints them: `1234` / `PARKER`, `2024101` / `DELACRUZ`, and the admin `admin_group2` / `7654`.
A secret scanner flagged commit `2ebb42d` for these values.
They are demo values and protect nothing.
The commit is on GitHub (`ToniYenC11/AKITA-demo`).
If `7654` or `admin_group2` is used anywhere real, change it there.
If the student numbers or surnames belong to real people, remove them.

Production must:

- Delete the mock login, the mock users, and the printed hints.
- Store only salted password hashes (for example Argon2 or bcrypt) on the server, or use the institution's single sign-on.

### SEC-5: Uploads load the whole body into memory, with no rate limit

Severity: Medium. Status: Open.

Where: `upload()` and `upload_stream()` in `demo/backend/app.py`.
The server reads the whole request body before it checks the size.
The limit is 100 MB (`MAX_BYTES` in `demo/backend/ingest.py`).
Several large uploads at the same time can use all the memory of the server.
Nothing limits how often one client can upload or ask.

Production must:

- Reject a body larger than the limit while it streams in, by `Content-Length` and by a byte count.
- Rate-limit uploads and questions for each user.

### SEC-6: PDF text goes into the prompt without isolation

Severity: Medium. Status: Open.

Where: `build_messages()` in `demo/backend/answer.py`.
Uploaded PDF text goes into the prompt as context.
A PDF can contain text that tells the model to ignore its rules.
The frontend renders every server string as text, so this cannot run code in the browser.
It can still make an answer wrong or leak other context.

Production must:

- Mark context clearly as data in the prompt, and keep the rules in the system message.
- Test the answer chain with hostile PDFs.

### SEC-7: Repository history and data handling

Severity: Low. Status: Mitigated.

- `.env` was in git until `fcfe71e`. It held only the database name, user, host, and port, with no password.
- A search of the whole history found no API key, GitHub token, or private key.
- `data/` is git-ignored since `8382304`, so client PDFs stay off GitHub. The 49 arXiv PDFs that were committed before that stay in the repository and its history.
- Uploaded PDFs are copied to `demo/store/<profile>/pdfs/`, which git ignores.

Production must:

- Keep client documents out of every repository.
- Run a secret scanner in CI.

## Data integrity

### DATA-1: Two writers on one library lost uploads

Severity: Critical. Status: Fixed in `66881ab`.

Where: `Store` in `demo/backend/store.py`.
Each `Store` object kept the library in memory and wrote the whole document list on each change.
When `make seed` and the server used the same library, the last writer overwrote the other one's papers on disk.
The server still listed the lost papers until it restarted.
Evidence: a CPU test on commit `66a5613` uploaded 4 PDFs (4 times `201 Created`) during a seed of 3 papers. Disk then held only the 3 seeded papers. The same test on `66881ab` kept all 7.
This is a likely cause of the client report: 85 papers uploaded, but only about 30 of them showed.
The client library was not available, so this is not confirmed.
On the client machine, a kept PDF in `pdfs/` with no row in `documents.json` is a lost upload.
The fix takes a file lock on each write, reloads first when another process wrote, and reloads on reads when the library changed.

Production must:

- Use a database with transactions (PostgreSQL is the plan, D-3), so that no process holds the only copy of the state.

### DATA-2: The file lock is not safe on NFS

Severity: High. Status: Open.

Where: `Store._writing()` in `demo/backend/store.py`.
The DATA-1 fix uses `filelock.FileLock`, which calls `fcntl.flock` on Linux and `msvcrt.locking` on Windows.
`flock` works between processes on one Linux machine.
It can fail between machines on NFS, and HPC home folders are often NFS.
If a seed on one node and the server on another node write the same library, DATA-1 can come back.
The first fix called `fcntl` directly, so the demo did not start on Windows; `filelock` fixed this.
The stamp check uses the `mtime_ns` of `documents.json`, which NFS can report late.

Production must:

- Use the database (see DATA-1).
- Until then, run the seed and the server on the same node.

### DATA-3: The store rewrites every file on each upload

Severity: Medium. Status: Accepted (demo only).

Where: `Store.add()` in `demo/backend/store.py`.
Each upload writes `vectors.npy`, `chunks.json`, and `documents.json` again in full.
The cost of an upload grows with the size of the library.
The whole library also lives in the memory of each process, and search is brute force.
This is fine for about 10,000 chunks.
With the client theses, the library has about 15,000 chunks (88 theses at about 130 chunks each, plus the arXiv papers).

Production must:

- Store chunks and vectors in rows (pgvector) and add them in one transaction for each document.

### DATA-4: Search can read a half-swapped library

Severity: Medium. Status: Open.

Where: `Store.search()` and `Store._read()` in `demo/backend/store.py`.
Search reads `self.vectors` and `self.chunks` without the lock.
A reload from another thread can replace them one at a time, so for a moment the two can have different lengths.
A question at that moment can fail with an index error or pair a vector with the wrong chunk.
No test covers this.

Production must:

- Read a consistent snapshot, for example one database query, or swap one immutable object.

### DATA-5: Each device profile has its own library

Severity: Medium. Status: Accepted (demo only).

Where: `demo/backend/device.py`.
The `cpu` profile (384-dim vectors) and the `gpu` profile (1,024-dim vectors) keep separate libraries in `demo/store/cpu/` and `demo/store/gpu/`.
The profile depends on `nvidia-smi` on the machine that runs the server.
On the HPC, a login node without a GPU picks `cpu`, and a GPU node picks `gpu`.
Papers uploaded on one node do not show on the other.
To a user, this looks like lost papers.
The health endpoint reports `device`, but the UI does not show it.

Production must:

- Use one embedding model for the whole library.
- Store the model name with each vector, and re-embed when the model changes.

### DATA-6: Orphan and missing kept PDFs

Severity: Low. Status: Open.

Where: `Store.add()` and `Store.pdf_path()` in `demo/backend/store.py`.
`add()` writes the PDF before the document row.
If the rest of `add()` fails, the PDF stays in `pdfs/` with no document.
Documents added before `b1ece16` have no kept PDF.
For them, the server uses `data/pdf/` when the file hash matches, else it answers `404 PDF_NOT_FOUND`.
Every PDF is stored twice, in `data/pdf/` and in `pdfs/`.

Production must:

- Store originals in one object store, keyed by the content hash, inside the same transaction as the document row.

## Ingestion

### ING-1: Reference-list cut dropped whole theses

Severity: High. Status: Fixed in `66881ab`.

Where: `clean_pages()` in `demo/backend/ingest.py`.
The ingest step drops all text from the first line that is only "References" or "Bibliography".
In theses, that line can be an entry in the table of contents.
Evidence: `4C-C3-ECOAQUA-FINAL-MANUSCRIPT-BSEE-JUNE-2023 - pdf.pdf` kept 11 chunks of 135 pages, because the cut happened on page 8.
Its real list on page 101 has the singular heading "REFERENCE", which the rule did not match.
The fix skips the heading on a page where most lines end in a page number, and matches capital "REFERENCE".
After the fix, that thesis keeps 163 chunks, and no arXiv paper changed.
Title-case "Reference" stays unmatched, because it is a common table column header.
The rule is still a heuristic.
A thesis with no references heading keeps its whole reference list and appendices, which carry names (see SEC-2).

Production must:

- Find the reference section and the appendices from the document structure (Docling layout), not from one line of text.

### ING-2: Seed missed `.PDF` files and lost all arXiv titles

Severity: High. Status: Fixed in `66881ab`.

Where: `main()` in `demo/backend/seed.py`.
The seed read only lower-case `*.pdf`, so it ignored 8 client files such as `2C_DEV~1.PDF`, with no message.
It sent every file name to arXiv as an ID.
One client file name made arXiv answer `400 Bad Request`, so all arXiv titles fell back to titles from the PDFs.
It skipped files with the same bytes as a stored paper, with no message.
An error that was not an `IngestError` stopped the whole seed.
The fix reads any case of `.pdf`, sends only arXiv-ID names, continues after errors, and prints added, present, and skipped files with the reason.
The seed still does not read subfolders.

### ING-3: Damaged and large client PDFs

Severity: Medium. Status: Partly fixed in `66881ab`.

Evidence from the 91 client files (2026-11-30):

- 3 files are damaged: one starts with zero bytes, one has random bytes, and one ends in zero bytes with no trailer. They are rejected as `NOT_PDF`. The message now says that the file may be damaged and must be exported again. The client must send new copies.
- 4 files are 28 to 62 MB, over the old 25 MB limit. The limit is now 100 MB.
- 1 file is a byte-for-byte copy of another client file. It is rejected as `DUPLICATE`, which is correct.

Production must:

- Try to repair damaged PDFs (for example with qpdf) before it rejects them.
- Show a per-file report after a batch upload.

### ING-4: Bad titles and bad section names

Severity: Medium. Status: Open.

Where: `bad_title()` and `get_title()` in `demo/backend/ingest.py`, and `HEADING` in the same file.
Some client theses get titles such as "COLLEGE OF ENGINEERING" or "Background of the Study".
`bad_title()` rejects "university", "department", and "institute", but not "college" or chapter headings.
Some stored `section` values are body text, for example "1 Classification accuracy MNIST", because the heading pattern matches numbered lines.
Some snippets show broken glyphs (□) from the PDF text layer.

Production must:

- Take titles from document metadata or the layout title block, and let an admin edit them.
- Take section names from the layout heading labels.

### ING-5: Scanned PDFs are rejected

Severity: Medium. Status: Open.

Where: `ingest_events()` in `demo/backend/store.py`.
A PDF with no text layer gives zero chunks and fails with `NO_TEXT`.
Older theses are often scans.

Production must:

- Run OCR on pages with no text layer. Docling has OCR, and it is already a dependency.

### ING-6: Seed and upload apply different rules

Severity: Low. Status: Open.

Where: `demo/backend/seed.py` and `demo/backend/app.py`.
The 100 MB limit applies only to HTTP uploads, so the seed loads larger files.
`python -m demo.backend.seed` stops with `FileNotFoundError` when `data/pdf/` is missing. Only `make seed` creates the folder.

Production must:

- Run one ingest service with one set of checks for every path into the library.

## Retrieval and answers

### RAG-1: The small CPU model often cites nothing

Severity: Medium. Status: Mitigated.

Where: `answer.py` with `llama3.2:3b`.
The 3B model often leaves out the `[n]` markers, or answers "There is no information in the context..." instead of the exact refusal text.
Since `8716494`, Chat lists all retrieved studies when no source is cited.
Since `66a5613`, search returns distinct studies and sends up to 10 passages, so the model has more context.

Production must:

- Measure citation rate and faithfulness on a golden set before it chooses a model (SL-2 in the plan).
- Check citations on the server and reject or retry answers without valid markers.

### RAG-2: Prompt budget rests on an estimate

Severity: Medium. Status: Open.

Where: `MAX_PASSAGES` in `demo/backend/store.py`, `num_ctx` in `demo/backend/answer.py`.
The prompt holds up to 10 chunks of 1,000 characters, on the estimate of 250 tokens each, in a 4,096-token window.
Measured prompts were about 2,300 to 2,600 tokens.
Text with many symbols or another language can use more tokens.
Ollama then cuts the prompt without an error.

Production must:

- Count tokens with the model's tokenizer and fit the passages to the window.

### RAG-3: A closed browser does not stop the model

Severity: Low. Status: Open.

Where: `chat_stream()` in `demo/backend/answer.py`.
When the browser disconnects, the server keeps the Ollama request until it ends.
Chat has no Stop button.
On a busy server, abandoned answers hold the model.

Production must:

- Cancel the model request when the client disconnects, and add a Stop control.

## Operations and performance

### OPS-1: Uploads are slow and block the client

Severity: High. Status: Open.

Where: `POST /api/documents` and `embed_passages()` in `demo/backend/store.py`.
On the CPU profile, fastembed takes about 0.45 s per chunk on the development laptop, whose CPU stays at 900 MHz.
One thesis of about 110 chunks takes 50 to 90 s.
The upload form waits on one synchronous request for each file.
At that rate, 85 uploads one by one take 1 to 2 hours.
A user who closes the page or loses the connection cannot see whether the upload finished.

Production must:

- Accept the file at once, queue the ingest as a background job, and show its status.
- Embed on a GPU or a batch worker.

### OPS-2: Network and cache faults hang the first question

Severity: Medium. Status: Partly fixed in `88ac3f9`.

Where: `_embedder()` in `demo/backend/store.py`.
fastembed kept its model in `/tmp/fastembed_cache`, and a reboot cleared it.
The first question after a reboot then downloaded the model.
On a network with broken IPv6, the Python connect hung for minutes, with no timeout, so Chat showed "Reading passages" forever.
The cache now lives in `~/.cache/fastembed` (or `FASTEMBED_CACHE_PATH`).
A new machine still downloads the model on first use, with no timeout.

Production must:

- Ship the models with the deployment, and never download at request time.
- Put a timeout on every network call.

### OPS-3: Small GPUs crash the GPU profile

Severity: Medium. Status: Open.

Where: `demo/backend/device.py`.
The `gpu` profile picks Qwen3 whenever `nvidia-smi` lists a GPU.
It does not check the memory.
The profile needs about 6 GB of VRAM.
On the 4 GB development laptop, a seed with the GPU profile ended the session.
`AKITA_DEVICE=cpu` is the workaround.

Production must:

- Check free VRAM before it picks models, and fall back with a clear log line.

### OPS-4: Development machine faults

Severity: Low. Status: Open.

- The system `ollama.service` on the development laptop crashes with `mkdir /mnt/ollama: permission denied`, because `/etc/systemd/system/ollama.service.d/override.conf` points `OLLAMA_MODELS` to a folder that does not exist. The fix needs sudo.
- The old `.venv` was copied from another folder, so its scripts pointed at that folder. Rebuilding it with `uv sync` fixed this.
- The local `main` and GitHub `ToniYenC11/AKITA` `main` share no commit. The demo is pushed to `ToniYenC11/AKITA-demo` instead.

## Frontend

### UI-1: Upload takes one file at a time

Severity: Medium. Status: Open.

Where: `demo/frontend/src/components/ManuscriptUploadSection.tsx`.
The admin form accepts one file.
The client uploaded 85 files one by one, and nothing showed which files failed.

Production must:

- Accept many files in one go, run them as background jobs (see OPS-1), and show one status line for each file.

### UI-2: Mock screens and layout defects

Severity: Low. Status: Open.

- Profile, bookmarks, prints, printer telemetry, admin logs, and most analytics are browser mocks. They reset when the page reloads.
- The chat layout hard-codes the 65 px navbar height.
- On screens shorter than about 500 px, the sidebar in the chat tab does not scroll.
- At 390 px, the "HPC GRID RAG" badge wraps to two lines.
- The UI does not show which device profile and library are active (see DATA-5).
