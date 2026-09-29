# Spec: query-api

```
COMPONENT:     query-api
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/api.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-API-1
DEPENDS_ON:    answer-chain
DECISIONS:     D-7, D-17
```

## Behaviour

1. A FastAPI app separate from `api_main.py`. Run: `uv run uvicorn akita.api:app --host 127.0.0.1 --port 8000`. One worker is enough.
2. `POST /query` takes JSON `{"question": str}` (1 to 2,000 characters after stripping) and returns `StreamingResponse(answer_stream(question), media_type="text/plain; charset=utf-8")`.
3. Before the stream starts, the handler checks the database and the LLM engine. If either is down, it returns 503 JSON and does not start a stream.
4. `GET /health` returns 200 with `{"database": "ok", "llm": "ok"}` when both answer within 2 s. Otherwise it returns 503 with the same keys, and the failed key holds `"error: <short reason>"`.
   - Database check: `SELECT 1` with a 2 s connect timeout.
   - LLM check: `GET <llm.base_url>/models` with a 2 s timeout (both Ollama and vLLM serve it).
5. For each query, it logs one line: question text, returned chunk ids, and the time spent in retrieve, rerank, first token, and total. No IP address and no user identifier (Data collected table).

## Interface

| Method | Path | Request | Success | Errors |
|---|---|---|---|---|
| POST | /query | `{"question": "..."}` | 200 text/plain stream: answer, separator, sources | 422 invalid body or length; 503 `{"detail": {"failed": "database"}}` or `{"detail": {"failed": "llm"}}` |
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

## Out of scope for this component

- Authentication, rate limiting, CORS, a web page. The tunnel is open only during a demo (Q-6). If Q-6 changes to public exposure, this spec changes first.
- Server-Sent Events (D-17).

## Acceptance

```
QA_ROWS:      S-22, S-23, S-24, A-14, A-15
TEST_CMD:     .venv/bin/python -m pytest tests/test_api.py
DONE_WHEN:    S-22 to S-24 pass with FastAPI TestClient and fakes; A-14 passes with a named outsider through the tunnel.
```

## Notes for the implementer

- Keep the downloader and the query API as two processes: the downloader must stay single-worker for its in-memory rate-limit state (design review, "what to leave alone").
- `curl -N -X POST -H 'Content-Type: application/json' -d '{"question":"..."}' <url>/query` is the whole client for the demo.
