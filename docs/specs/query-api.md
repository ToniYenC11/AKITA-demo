# Spec: query-api

```
COMPONENT:     query-api
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          akita/api.py (planned, not built)
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-API-1
DEPENDS_ON:    answer-chain
DECISIONS:     D-17, D-22, D-23, D-29
```

## Behaviour

1. A FastAPI app separate from `api_main.py`. Run: `uv run uvicorn akita.api:app --host 127.0.0.1 --port 8000`. One worker is enough.
2. `POST /query` takes JSON `{"question": str}` (1 to 2,000 characters after stripping) and returns `StreamingResponse(answer_stream(question), media_type="text/plain; charset=utf-8")`.
3. Before the stream starts, the handler checks the database and the LLM engine. If either is down, it returns 503 JSON and does not start a stream.
4. `GET /health` returns 200 with `{"database": "ok", "llm": "ok"}` when both answer within 2 s. Otherwise it returns 503 with the same keys, and the failed key holds `"error: <short reason>"`.
   - Database check: `SELECT 1` with a 2 s connect timeout.
   - LLM check: `GET <OLLAMA_URL>/api/tags` with a 2 s timeout, as the demo does (`demo/backend/app.py`).
5. The handler stops the stream 58 s after the request arrives and writes the answer-chain error line (D-23). With the 55 s read timeout in generation, no user waits a full minute.
6. `POST /documents` takes an admin upload (D-29). It applies SEC-2, SEC-3 (in parse-chunk), and SEC-11, then runs the same ingest pipeline as `make ingest` for one PDF.
7. `GET /documents/{doc_id}/pdf` returns the stored PDF of one document, with the SEC-6 headers.
8. For each query, it logs one line: question text, returned chunk ids, and the time spent in retrieve, rerank, first token, and total. No IP address and no user identifier (Data collected table).

## Interface

| Method | Path | Request | Success | Errors |
|---|---|---|---|---|
| POST | /query | `{"question": "..."}` | 200 text/plain stream: answer, separator, sources | 422 invalid body or length; 503 `{"detail": {"failed": "database"}}` or `{"detail": {"failed": "llm"}}` |
| POST | /documents | raw PDF bytes, `Content-Type: application/pdf`, `?filename=` (admin only) | 201 `{"document": {...}}` | 401, 403, 400 not a PDF, 409 duplicate, 413 too large, 422 no text or bad file name, 429 too many uploads |
| GET | /documents/{doc_id}/pdf | none | 200 `application/pdf` with the SEC-6 headers | 401, 404 |
| GET | /health | none | 200 `{"database": "ok", "llm": "ok"}` | 503 same shape with the failed key set to `"error: ..."` |

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Missing, empty, or oversized question | Pydantic validation | 422 | none |
| Database down | 503 naming `database` | 503 | ERROR |
| LLM engine down | 503 naming `llm` | 503 | ERROR |
| Engine fails mid-stream | The stream ends with the error line from answer-chain; status stays 200 (headers were already sent) | stream line | ERROR |
| Client disconnects mid-stream | Stop consuming the chain | none | INFO |
| Unexpected exception before streaming | 500 with `{"detail": "internal error"}`; never a stack trace in the body | 500 | ERROR with traceback |

## Security requirements (targets; no code meets them yet)

The 2026-12-02 security review of the demo code found these issues.
Each line is a production requirement for the query API and its deploy.
Severity is in brackets.

| ID | Severity | Requirement | Error case or acceptance | QA row |
|---|---|---|---|---|
| SEC-1 | [high] | Server-side authentication. The API checks a session or a token on every `/api` and `/query` route. Upload and delete are admin-only. No credential is in the frontend bundle. The demo login is a client-side mock with hardcoded credentials (`demo/frontend/src/lib/mockServer.ts`, `LoginForm.tsx`). | No or bad credential: 401. A non-admin on upload or delete: 403. A search of the built bundle finds no credential | S-28 |
| SEC-2 | [high] | Reject a request whose `Content-Length` is above the cap before it reads the body, then read the body as a stream with a running byte count. Limit the number of uploads at the same time. The demo reads the whole body into memory before the size check. | Over the cap: 413 before the body is read. A stream that passes the cap: 413, and the read stops. Too many uploads at the same time: 429 | S-29 |
| SEC-4 | [medium] | A per-user rate limit and a bounded queue on `POST /query`. One request holds the GPU for up to 58 s (D-23), so one client must not deny service to the 3 target users. | Over the rate limit: 429. Queue full: 503. Neither starts an LLM call | S-30 |
| SEC-6 | [medium] | Send `Content-Security-Policy: sandbox` and `X-Content-Type-Options: nosniff` on the PDF response, or serve the PDFs from a separate origin. Use only the stored basename (`Path(...).name`) to build the file path. | The PDF response has both headers. A path with `..` or `/` returns 404 | S-31 |
| SEC-7 | [medium] | Security headers on every response: `Content-Security-Policy` (with `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`. | Every route, including errors, has the four headers | S-32 |
| SEC-8 | [medium] | Deploy: PostgreSQL binds 127.0.0.1 only, with `restart: unless-stopped` (D-25 item 3). The API connects as a least-privilege role, not the superuser. | See S-33 | S-33 |
| SEC-10 | [low] | Public `GET /health` returns only the status keys. Model names, device, and counts are behind authentication. Operator hints (for example "Run: ollama pull <model>") go to the log only, never to the client. | The public health body has only `database` and `llm`. No error body holds a shell command | S-34 |
| SEC-11 | [low] | Cap it at 255 characters, strip control characters, and store only the basename. | A 256-character name: 422. Control characters and directory parts are removed before storage | S-35 |
| SEC-12 | [low] | Deploy: Ollama listens on 127.0.0.1 only (`OLLAMA_HOST`, D-25 item 2). `OLLAMA_URL` points at localhost. | See S-33 | S-33 |
| SEC-14 | [low] | Deploy: the downloader (`api_main.py`) has no authentication, so its uvicorn never binds a public interface. | See S-33 | S-33 |
| SEC-15 | [info] | Keep the good controls of the demo: every server string is rendered as a text node in any web client (never `innerHTML` or `dangerouslySetInnerHTML`), and file paths use only `Path(...).name`. | Code review on every client change | none (review rule) |

## Out of scope for this component

- CORS and a web page. The tunnel is open only during a demo (Q-6).
  If Q-6 changes to public exposure, this spec changes first.
  Authentication and rate limiting are now in scope (SEC-1, SEC-4).
- Server-Sent Events (D-17).

## Acceptance

```
QA_ROWS:      S-22, S-23, S-24, S-28 to S-35, A-14, A-15
TEST_CMD:     .venv/bin/python -m pytest tests/test_api.py
DONE_WHEN:    S-22 to S-24 pass with FastAPI TestClient and fakes; A-14 passes with a named outsider through the tunnel.
```

## Notes for the implementer

- Keep the downloader and the query API as two processes: the downloader must stay single-worker for its in-memory rate-limit state (design review, "what to leave alone").
- `curl -N -X POST -H 'Content-Type: application/json' -d '{"question":"..."}' <url>/query` is the whole client for the demo.
