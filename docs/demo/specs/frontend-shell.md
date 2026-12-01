# Spec: frontend-shell

```
COMPONENT:     frontend-shell (includes mock-server and the base of akita-client)
OWNER_AGENT:   coding-frontend
ROOT:          demo/frontend
STAGE:         AWAITING-IMPL
IMPLEMENTS:    RF-1, RF-2, RF-8, RF-9, RF-10, RF-11
DEPENDS_ON:    static-mount
DECISIONS:     DF-1, DF-2, DF-3, DF-5, design review raijin-frontend-v1 (Adjust, 2026-11-29)
```

Source app: `/mnt/projects/home01/Programming_Projects/RAIJIN` (read only, not a git repo).
API contract: `docs/plan/naive-rag-demo.md` section 3.

## Behaviour

1. `demo/frontend/` becomes the RAIJIN Vite project.
   Delete the old `index.html`, `app.js`, and `style.css`.
   Copy from RAIJIN only: `index.html`, `package.json`, `bun.lock`, `tsconfig.json`, `vite.config.ts`, `.gitignore`, `public/`, `src/`.
   Do not copy `server.ts`, `metadata.json`, `.env.example`, `assets/`, the root `spideyman.svg`, or `node_modules/`.
2. `package.json`: name `akita-demo-frontend`.
   Scripts: `dev` = `vite --host 127.0.0.1 --port 5173`, `build` = `vite build`, `preview` = `vite preview`, `lint` = `tsc --noEmit`, `test` = `bun test`.
   Remove `express`, `@google/genai`, `dotenv`, `tsx`, `esbuild`, `@types/express`.
   Add dev dependency `@types/bun` (types for `bun:test`).
   Remove any other dependency only when `grep` shows no import of it.
   Run `bun install` so `bun.lock` matches.
3. `vite.config.ts`: add `server.proxy` so `/api` goes to `http://127.0.0.1:5002`. NDJSON responses must stream through the proxy (risk KF-2).
4. `src/lib/akita.ts` is the only module that calls an AKITA endpoint (`/api/documents`, `/api/ask*`, `/api/health`). It throws `AkitaError` on every failure.
5. `src/lib/mockServer.ts` answers kiosk paths from in-memory browser state. It is ported from RAIJIN `server.ts` without Gemini. First line comment: fake on purpose.
   It matches only these path prefixes: `/api/auth/`, `/api/printer/`, `/api/user/`, `/api/admin/`.
   Port: login, profile update, bookmarks (GET, POST, DELETE), prints (GET), print job (POST), printer status, refill, toggle-connection, admin logs, admin analytics.
   Do not port: manuscripts search, rag-query, upload, edit, delete, reading history.
6. `src/lib/api.ts` `safeFetchJson(url, options)` answers only from `mockRequest`. It never calls `fetch`.
   It returns `body` when `status < 400`, else `null`. For a path that `mockRequest` does not match, it logs `console.error` and returns `null`.
   `LoginForm` calls `mockRequest` directly so it can show the 401 `error` text.
7. The `Manuscript` type and `INITIAL_MANUSCRIPTS` are deleted. Every screen uses `LibraryDocument` (below).
   The mock data keeps the seed users, the printer status, logs, and analytics. It holds no author field and no manuscript list.
8. Student library (the "search" tab): loads `listDocuments()` on mount. A text box filters by title in the browser (case-insensitive substring), as the user types.
   Each card shows: title, filename, pages, passages (`chunks`), and the added date (`added_at` as a local date).
   Actions: Bookmark toggle and Print, both mock. Bookmarks store document ids and resolve against the loaded list.
9. Admin manuscripts table and the Django-admin mock table: rows from `listDocuments()`, columns title, filename, pages, passages, added. No edit or delete control.
10. Admin upload (`ManuscriptUploadSection`): a PDF file picker plus an optional title field. It calls `uploadDocument(file, title)`.
    While busy, the button is disabled and shows "Indexing. About 1 minute per paper on CPU."
    On success, the admin and student lists show the new document on top without a reload, and a success line names the title.
    On failure, the section shows `AkitaError.message` next to the button.
11. Admin analytics: "total manuscripts" and "vector count" come from `health()` (`documents`, `chunks`). The other numbers stay mock.
12. Delete these, with their state, handlers, imports, and nav items: `PdfManuscriptViewer.tsx`, the per-paper RAG question box, the reading-history tab, the category chips and filter, the search latency and `hpcIndexScore` displays, admin edit and delete.
13. Remove every UI element that shows a field `LibraryDocument` does not have. Do not invent a value.
    Remove every author display, author input, and author word in copy, placeholders, and mock data (RF-10). The words "authentication" and "authorized" stay.
    Rewrite copy that names Gemini so it states AKITA facts, for example: "PDFs are split into passages and embedded locally. About 1 minute per paper on CPU."
14. Keep the RAIJIN name, colours, layout, spideyman assets, and every other screen as they are.

## Interface

```ts
// src/lib/akita.ts (TF-2 part; TF-3 adds the stream functions)
export interface LibraryDocument { id: string; title: string; filename: string; pages: number; chunks: number; added_at: string }
export interface Health { status: string; documents: number; chunks: number; llm: string; llm_ready: boolean }
export class AkitaError extends Error { status: number; code: string }   // status 0 means no HTTP response
export async function errorFrom(res: Response): Promise<AkitaError>
export async function listDocuments(): Promise<LibraryDocument[]>           // GET /api/documents -> .documents
export async function uploadDocument(file: File, title?: string): Promise<LibraryDocument> // POST /api/documents?filename=&title=
export async function health(): Promise<Health>

// src/lib/mockServer.ts
export function mockRequest(method: string, path: string, body?: unknown): { status: number; body: unknown } | null
```

`errorFrom` rule: when the JSON body has `detail.code` and `detail.message`, use them.
Else use code `HTTP_<status>` and message `Request failed (<status>)` (demo spec section 3).
A `fetch` that throws becomes `AkitaError(0, "NETWORK", "Cannot reach the AKITA server. Is it running on port 5002?")`.
`uploadDocument` sends `fetch(url, { method: "POST", headers: { "Content-Type": "application/pdf" }, body: file })`, with `filename` and `title` URL-encoded.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Backend down when a library screen loads | The list area shows the `NETWORK` message and a "Try again" button. Never an empty list with no message. | `AkitaError` status 0 | nothing |
| Library is empty (0 documents) | The list shows "The library is empty." Admin view adds "Upload a PDF in the Upload tab." | 200, `[]` | nothing |
| File larger than 104,857,600 bytes | Reject in the browser before sending, with the `TOO_LARGE` text "The file is larger than 100 MB." | none sent | nothing |
| Server rejects the upload (`NOT_PDF`, `DUPLICATE`, `NO_TEXT`, `TOO_LARGE`, `MISSING_FILENAME`) | Show `message` next to the upload button. The form keeps the chosen file. | 400/409/413/422 | nothing |
| Validation error (422 with list `detail`) | Show `Request failed (422)`. | 422 | nothing |
| Unknown mock path in `safeFetchJson` | Return `null`. | `null` | `console.error` with the path |
| A bookmark id no longer in the library | Skip it in the bookmarks tab. | none | nothing |

Never copy the RAIJIN `catch (e) { console.error(e) }` pattern for an AKITA call. Every AKITA failure reaches the screen.

## Out of scope for this component

- The Chat view, `askStream`, `readNdjson`, and the citation splitter (component `chat`, TF-3).
- Any edit under `demo/backend/`.
- A PDF viewer, per-paper chat, real login, upload progress bar.
- Restyling RAIJIN screens beyond what the removals need.

## Acceptance

```
QA_ROWS:      AF-1, AF-2 (proxy part), AF-8, AF-9, AF-10, AF-11, SF-5, SF-6
TEST_CMD:     bun run --cwd demo/frontend lint && bun run --cwd demo/frontend test && bun run --cwd demo/frontend build
DONE_WHEN:    tsc is clean, bun test passes, the build writes demo/frontend/dist, and the grep checks of AF-10 and AF-11 print nothing.
```

## Notes for the implementer

- `tsc --noEmit` lists every read of a deleted `Manuscript` field. Use it as the work list.
- `bun run` launches Vite and tsc with Node (Node v24.18 is installed). Use `bun run test`, never plain `bun test` from the repo root.
- Every server string renders as a React text node. Never use `dangerouslySetInnerHTML`, `innerHTML`, or `document.write`.
- The root `.gitignore` does not ignore `node_modules/`. The copied `demo/frontend/.gitignore` does. Keep it.
