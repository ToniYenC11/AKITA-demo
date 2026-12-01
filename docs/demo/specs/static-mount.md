# Spec: static-mount

```
COMPONENT:     static-mount
OWNER_AGENT:   coding-backend
ROOT:          demo/backend/app.py
STAGE:         AWAITING-IMPL
IMPLEMENTS:    RF-1, RF-12
DEPENDS_ON:    none
DECISIONS:     DF-1
```

## Behaviour

1. The app mounts `demo/frontend/dist` at `/` with `StaticFiles(..., html=True)`, after every `/api` route, as today.
2. The mount happens only when `demo/frontend/dist` is a directory. Without it, every `/api` route still works.
3. No other backend behaviour changes.

## Interface

The only edit is the directory path in the existing mount block at the end of `app.py` (`ROOT / "frontend"` becomes `ROOT / "frontend" / "dist"`).
Keep the existing one-line comment, and update it if it names the folder.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| `dist/` does not exist (no build yet) | No mount. `/api/*` works. `/` returns 404. | 404 on `/` | nothing |
| A path under `/api` that has no route | FastAPI 404 JSON, never `index.html` | 404 | nothing |

## Out of scope for this component

- No SPA fallback route. The React app has no client-side URL routing.
- No change to any endpoint, error code, or test fixture.
- No edit to `demo/frontend/`.

## Acceptance

```
QA_ROWS:      AF-1, AF-12
TEST_CMD:     uv run --with pytest pytest demo/backend -q
DONE_WHEN:    All backend tests pass (60 today) and the mount points at demo/frontend/dist.
```

## Notes for the implementer

The Vite build writes `demo/frontend/dist/`. The root `.gitignore` already ignores `dist/`.
A trivial path change needs no new test. The browser E2E in TF-4 checks the served page.
