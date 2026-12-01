# RAIJIN frontend for the naive RAG demo — plan

Status: planning closed 2026-11-29. Build order in section 7.
Owner of rulings: tech-lead, on behalf of the captain. The captain can override any ruling marked `two-way`.
This plan belongs to the demo track (`demo/`). It does not change any document of the AKITA v2 track.
The HTTP API contract stays as written in `docs/plan/naive-rag-demo.md` section 3. This plan adds no endpoint.

## 1. Problem statement

The captain wants the RAIJIN React app to replace the plain HTML demo frontend.
The captain wants a "Chat" button in the RAIJIN side navigation.
The Chat view asks questions of the AKITA paper library and streams the cited answer from the existing backend.
RAIJIN arrives with its own Express server, a Gemini client, and an in-memory mock database.
The real work is to remove that second server and connect the RAIJIN screens to AKITA without a fake library or an author name in the UI.

Restatement, smaller than the pitch: one FastAPI process serves the built React app and the API.
RAIJIN kiosk features with no AKITA equivalent (login, printer, bookmarks, print jobs, admin logs) stay as browser-side mocks.
The library, the upload, and the Chat use the real AKITA endpoints.

## 2. Requirements and acceptance criteria

Every requirement has an observable acceptance criterion.
Acceptance rows in `docs/demo/test-plan.json` carry the same IDs with the `AF-` prefix.

| ID | Requirement | Acceptance criterion (observable) |
|---|---|---|
| RF-1 | One server serves the React app and the API in production mode. | After `bun run --cwd demo/frontend build`, `uv run uvicorn demo.backend.app:app --port 5002` serves the RAIJIN login page at `http://127.0.0.1:5002/`, and `/api/health` still returns JSON. No Node process runs. |
| RF-2 | A Vite dev server proxies `/api` to the backend for development. | `bun run --cwd demo/frontend dev` serves the app at `http://127.0.0.1:5173/`; a chat answer streams through the proxy token by token. |
| RF-3 | Both side navigation bars (student and admin) show a "Chat" button that opens the Chat view. | Log in as student `1234` / `PARKER`, click "Chat": the Chat view shows. Repeat as admin `admin_group2` / `7654`. |
| RF-4 | The Chat view streams the answer from `POST /api/ask/stream`. | Ask a question that a seeded paper answers. Text appears in pieces before the `done` event. A waiting state with an elapsed-seconds counter shows until the first piece. |
| RF-5 | Each answer shows its sources: cited first as `[n] Title — Section, p. Page`, uncited behind a "Show all retrieved" toggle. Each `[n]` marker in the answer links to its source. | After `done`, click a `[n]` marker: the source `n` scrolls into view and is highlighted. The toggle reveals the uncited sources. A source with `section: null` shows no section text. |
| RF-6 | The Chat view shows a clear error for `LLM_UNAVAILABLE`, `LLM_TIMEOUT`, `EMPTY_LIBRARY`, and an unreachable server. | Stop Ollama and ask: the answer bubble shows the "model is offline" error with the server message and a Retry button. The page stays usable. |
| RF-7 | Chat history stays in client state for the session. | Ask two questions, switch to another tab, return: both questions and answers are still there. Reload or log out: the history is empty. |
| RF-8 | The library screens list the real AKITA documents from `GET /api/documents`. | The student library and the admin manuscripts table show the 50 seeded titles, newest first. No mock manuscript shows. |
| RF-9 | Admin upload sends the PDF to `POST /api/documents` and shows the server result. | Upload a new PDF: it appears at the top of the library without a reload. Upload it again: the `DUPLICATE` message shows. |
| RF-10 | No author name and no author field anywhere in the UI. | `grep -rniE "author" demo/frontend/src | grep -viE "authenticat|authoriz"` prints nothing. Ask "who wrote <seeded title>": no person name shows in the sources. |
| RF-11 | No server string is rendered as HTML. | `grep -rnE "dangerouslySetInnerHTML|innerHTML|document\.write" demo/frontend/src` prints nothing. |
| RF-12 | The backend keeps its behaviour. | `uv run --with pytest pytest demo/backend -q` passes (60 tests or more). |

## 3. Non-goals

- No new backend endpoint, no CORS, no second server process in production.
- No in-app PDF viewer. The RAIJIN viewer is deleted.
  Update 2026-11-30: each Chat source title opens the original PDF in a new browser tab (`GET /api/documents/{id}/pdf`).
- No per-paper chat. `POST /api/ask` searches the whole library. Chat replaces the per-paper Gemini assistant.
- No Gemini, no Express, no API key of any kind.
- No real login or real users. The login stays a browser-side mock with the RAIJIN seed users.
- No edit or delete of library documents. AKITA has no endpoint for them.
- No chat persistence across reloads, no multi-conversation list, no Stop button, no `k` selector.
- No category, keyword, abstract, view count, or author field. AKITA documents do not have them.

## 4. Scope

v1 (this session): RF-1 to RF-12.

v2, each with its promotion trigger:

- Stop button that cancels a running answer. Trigger: the backend cancels the Ollama call on client disconnect. Today it does not, so a Stop button only hides the wait.
- Upload progress bar from `POST /api/documents/stream`. Trigger: the captain asks for it after a demo with a slow upload.
- "Ask about this paper" from a library card. Trigger: the backend gains a document filter on ask.

Never: a PDF viewer that renders server HTML; any author field.

## 5. Decisions

```
DECISION:     DF-1 Where the React app lives and how it is served
OPTIONS:      (a) Vite project replaces demo/frontend/, FastAPI mounts demo/frontend/dist, Vite dev proxy to 5002;
              (b) keep the Express server as a second process that proxies /api;
              (c) commit the built dist/ so no build step is needed to run.
CHOSEN:       (a). One process in production, which the captain prefers and the demo spec assumes (no CORS).
COST:         Production needs a build step first (bun run --cwd demo/frontend build). dist/ is git-ignored, so a fresh clone shows no UI until the build runs.
              app.py changes one path. This is the only backend edit.
DOOR:         two-way
CLASS:        AGENT
VERIFIED:     2026-11-29: app.py mounts ROOT/"frontend" with html=True after all /api routes; .gitignore ignores dist/; bun 1.4.2 and node v24.18.0 are installed.
REVISIT_IF:   The demo must run on a machine without bun or node.
```

```
DECISION:     DF-2 Which RAIJIN features use AKITA and which stay mock
OPTIONS:      (a) library, upload, chat on AKITA; kiosk features as a browser-side mock; delete screens that need data AKITA lacks;
              (b) keep all RAIJIN mock data, including mock manuscripts, and add Chat beside it;
              (c) delete every mock feature and keep only library, upload, chat.
CHOSEN:       (a). (b) shows fake papers next to a Chat that cites real ones, and the mock papers carry author names. (c) deletes screens the captain did not ask to delete.
COST:         The PDF viewer, the reading-history tab, the category filter, and admin edit/delete disappear. Mock state resets on every reload.
DOOR:         two-way (RAIJIN source stays untouched at ../RAIJIN)
CLASS:        AGENT
VERIFIED:     2026-11-29: RAIJIN calls 20 Express routes; 3 use Gemini (search, rag-query, upload); the viewer prints through document.write with interpolated manuscript fields.
REVISIT_IF:   The captain wants the kiosk login or printer to be real.
```

Feature map for DF-2:

| RAIJIN feature | Source after this plan |
|---|---|
| Student library (search tab), admin manuscripts table, Django-admin mock table | AKITA `GET /api/documents`; title filter in the browser |
| Admin upload | AKITA `POST /api/documents` (raw PDF body) |
| Chat (new, both sidebars) | AKITA `POST /api/ask/stream` |
| Admin analytics: manuscript count and vector count | AKITA `GET /api/health` (`documents`, `chunks`) |
| Login, profile edit, printer status/refill/toggle, print job, prints list, bookmarks, admin logs, other analytics | Browser-side mock (`src/lib/mockServer.ts`), ported from `server.ts` without Gemini |
| PDF viewer, per-paper RAG sidebar, HTML print, reading history, category filter, admin edit/delete | Deleted |

```
DECISION:     DF-3 How mock routes leave the Express server
OPTIONS:      (a) port the non-Gemini handlers to src/lib/mockServer.ts; safeFetchJson answers mock paths from it;
              (b) rewrite each component to call mock functions directly.
CHOSEN:       (a). Components keep their existing safeFetchJson calls, so the diff stays small.
COST:         One routing table in the browser that mimics HTTP. It is fake on purpose and must say so in a one-line comment.
DOOR:         two-way
CLASS:        AGENT
VERIFIED:     2026-11-29: all mock calls go through safeFetchJson except LoginForm (raw fetch).
REVISIT_IF:   A mock feature becomes real; then that path leaves the table.
```

```
DECISION:     DF-4 Chat answer rendering and state
OPTIONS:      (a) state lifted to App, plain text while streaming, citation chips after done, done.answer replaces the streamed text;
              (b) parse citations live during streaming.
CHOSEN:       (a). Sources arrive only with done, so a chip during streaming has no target. done.answer is the fully scrubbed text (demo spec section 8).
COST:         [n] markers show as plain text for the seconds the stream runs.
DOOR:         two-way
CLASS:        AGENT
VERIFIED:     2026-11-29: answer.stream yields {"type":"token","text"} then {"type":"done","answer","sources","model"}; app.py yields {"type":"error","code","message"} mid-stream.
REVISIT_IF:   Never, for the demo.
```

```
DECISION:     DF-5 Frontend test runner
OPTIONS:      (a) bun test for the pure functions in src/lib, plus @types/bun for tsc; (b) Vitest; (c) no test.
CHOSEN:       (a). bun test ships with bun, so only a types package is new.
COST:         One dev dependency (@types/bun). Component behaviour is checked in the browser, not by a test.
DOOR:         two-way
CLASS:        AGENT
VERIFIED:     [Likely] bun test runs *.test.ts with no config; the implementer confirms through Context7 before use.
REVISIT_IF:   Component tests become necessary.
```

Design review `raijin-frontend-v1` (design-reviewer, 2026-11-29) returned **Adjust**. Applied before the specs:

- `App` owns the chat turns, the busy flag, and the `AbortController` through one `useChat()` hook. Logout aborts the stream.
- AKITA calls never go through `safeFetchJson`. `safeFetchJson` answers mock paths only and never calls `fetch`. A test proves AKITA paths never match the mock table (SF-5).
- The shell shows every `AkitaError` message on screen. The RAIJIN `catch (e) { console.error(e) }` pattern is not used for AKITA calls.
- One `ChatView` component with one prop object. Each dashboard adds one tab value and one render line.

## 6. Risks

| ID | Risk | Mitigation or acceptance |
|---|---|---|
| KF-1 | The system Ollama service crash-loops (`mkdir /mnt/ollama: permission denied`, restart counter above 600 on 2026-11-29). Chat cannot answer. | E2E runs a user-level `ollama serve` with the models in `~/.ollama/models`. The captain fixes the service (needs sudo). Open question QF-2. |
| KF-2 | The Vite proxy buffers NDJSON, so dev mode shows the answer in one piece. | AF-2 checks token streaming through the proxy. If it buffers, the fix stays in `vite.config.ts`. |
| KF-3 | The RAIJIN refactor removes a field that a screen still reads, and the screen crashes at run time. | `tsc --noEmit` catches every read of a removed field. E2E opens every tab as student and admin. |
| KF-4 | One answer takes 10 to 90 s on CPU; the user thinks the app froze. | Waiting state with elapsed seconds and the text "Reading passages. This can take up to a minute on CPU." |
| KF-5 | An author name reaches the UI through a mock string or a snippet. | Mock data loses every author field; RF-10 grep; snippets come scrubbed from the backend (known residual in the demo spec section 4). |

## 7. Build order

Estimates are in agent tasks, doubled.

| Task | Objective | Done when | Size (x2) | De-risks |
|---|---|---|---|---|
| TF-1 | Static mount: FastAPI serves `demo/frontend/dist`. | Backend tests pass; `/` serves `dist/index.html` when it exists. | 1 small (x2 = 2) | RF-1 |
| TF-2 | Shell: RAIJIN copied into `demo/frontend/`, Express and Gemini removed, mock server ported, library and upload on AKITA, authors and viewer removed. | AF-1, AF-8, AF-9, AF-10, AF-11 pass; `tsc --noEmit` clean; build passes. | 1 large (x2 = 2 large) | KF-3, RF-1 |
| TF-3 | Chat: streaming client, citation splitter with tests, Chat view, nav buttons. | AF-3 to AF-7 pass; `bun test` passes. | 1 large (x2 = 2 large) | RF-3 to RF-7 |
| TF-4 | E2E in a real browser, dev and prod, polish fixes. | All AF rows pass or have a named blocker. | 1 session (x2 = 2) | KF-1, KF-2 |

Cut ladder, decided now. If the work runs 50 percent over, drop in this order:

1. The admin analytics numbers from `/api/health` (keep the mock numbers, but label them "demo data").
2. The Django-admin mock tab (delete it instead of rewiring it).
3. The Chat Retry button (the user retypes the question).

## 8. Learning debt ledger

| Item | Class | Skipped | Why acceptable | Trigger that forces learning |
|---|---|---|---|---|
| React + Vite app structure, antd, Tailwind | AGENT | How the RAIJIN screens compose | Captain delegates frontend (profile). | A UI bug that the agent cannot fix in one attempt. |
| NDJSON stream reading with `ReadableStream` | AGENT | Byte-to-line decoding details | Covered by `bun test` cases. | A stream that shows broken characters or lost lines. |
| Browser-side mock server | AGENT | Its routing table | It is fake data with no persistence. | Any mock feature becomes real. |

## 9. Open questions

| ID | Question | Owner |
|---|---|---|
| QF-1 | Is there a dated event (demo, defence, post) for this RAIJIN build? The contract holds `ship_date: null` until then. | captain |
| QF-2 | Fix the system Ollama service: `OLLAMA_MODELS=/mnt/ollama/models` is not traversable for the `ollama` user. | captain (needs sudo) |
| QF-3 | Keep the RAIJIN mock kiosk features (login, printer, bookmarks), or cut them to library, upload, and Chat only? DF-2 keeps them. | captain |
| QF-4 | Commit the change? This plan does not commit. | captain |
