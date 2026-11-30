# Spec: chat

```
COMPONENT:     chat
OWNER_AGENT:   coding-frontend
ROOT:          demo/frontend/src
STAGE:         AWAITING-IMPL
IMPLEMENTS:    RF-3, RF-4, RF-5, RF-6, RF-7, RF-11
DEPENDS_ON:    frontend-shell
DECISIONS:     DF-4, DF-5, design review raijin-frontend-v1 (Adjust, 2026-11-29)
```

## Behaviour

1. Both sidebars (student and admin) show a "Chat" item with the lucide `MessageSquare` icon.
   Student: directly after the library ("search") item. Admin: directly after "Manuscripts".
   It uses the same active and hover styles as its siblings. Clicking it shows `<ChatView {...chat} />` in the main area.
2. `App` calls `useChat()` once and passes its result to both dashboards. The hook owns the turns, the busy flag, and the `AbortController`.
   A tab switch does not stop or lose a running answer. `handleLogout` calls `chat.reset()`, which aborts the stream and clears the turns. A reload clears the turns.
3. One question runs at a time. Send is disabled while `busy`, when the trimmed text is empty, or when it is longer than 1,000 characters.
4. A new turn starts in `waiting`. The bubble shows a spinner, "Reading passages… <s> s" (elapsed whole seconds, updated each second), and "This can take up to a minute on CPU."
5. The first `token` event moves the turn to `streaming`. The bubble shows the joined token text as plain text with `white-space: pre-wrap`.
6. The `done` event moves the turn to `done`. The bubble text becomes `done.answer` (the fully scrubbed answer replaces the streamed text).
   The answer renders through `splitCitations`. A number `n` with a source `n` renders as a small button `[n]`; any other number renders as plain text `[n]`.
7. Below a done answer, "Sources" lists the cited sources in rank order as `[n] Title — Section, p. Page`, with the snippet under it, clamped to 2 lines, in a muted colour.
   When `section` is `null`, write `[n] Title — p. Page`.
   Uncited sources stay behind a "Show all retrieved (<count>)" toggle, which becomes "Hide uncited sources" when open.
   When no source is cited, show "The answer cites no source. These studies match your question best:", list all retrieved sources, and show no toggle (changed 2026-11-30).
8. Clicking a `[n]` button opens the toggle if source `n` is uncited, scrolls source `n` into view (smooth, nearest), and highlights it with an indigo ring for 2 s.
9. Errors render in the answer bubble: a title by code, the server `message` under it, and a "Retry" button. Retry runs the same question again in the same turn.
   Titles: `LLM_UNAVAILABLE` "The language model is offline.", `LLM_TIMEOUT` "The model took longer than 180 seconds.", `EMPTY_LIBRARY` "The library is empty.", `NETWORK` "Cannot reach the AKITA server.", any other "The request failed."
10. Composer: a textarea that grows from 1 to 6 rows, placeholder "Ask about the papers in the library…".
    Enter sends; Shift+Enter adds a new line. A counter `<n>/1000` shows when the length passes 800 and turns red past 1,000.
    After a turn ends, focus returns to the textarea.
11. Header: "Ask the library". Sub-line: "Answers use only the papers in the AKITA library. Local model, 10 to 60 seconds per answer."
    Empty state: "Ask a question about the papers in the library."
12. The message list scrolls inside the view. On a new turn, and on each token when the user is within 120 px of the bottom, it scrolls to the bottom.
    The list has `aria-live="polite"`. Each citation button has `aria-label="Show source <n>"`.
13. All text renders as React text nodes. No HTML from any server string.

## Interface

```ts
// src/lib/akita.ts (additions)
export interface Source { n: number; document_id: string; title: string; section: string | null; page: number; score: number; cited: boolean; snippet: string }
export interface AskDone { answer: string; sources: Source[]; model: string }
export async function* readNdjson(body: ReadableStream<Uint8Array>): AsyncGenerator<unknown>
export async function askStream(question: string, onToken: (text: string) => void, signal?: AbortSignal): Promise<AskDone>
// POST /api/ask/stream, body {"question": question, "k": 5}

// src/lib/citations.ts
export function splitCitations(text: string): Array<string | number>

// src/lib/useChat.ts
export type TurnStatus = 'waiting' | 'streaming' | 'done' | 'error'
export interface ChatTurn { id: string; question: string; status: TurnStatus; text: string; startedAt: number; done?: AskDone; error?: { code: string; message: string } }
export interface Chat { turns: ChatTurn[]; busy: boolean; ask(question: string): void; retry(turnId: string): void; reset(): void }
export function useChat(): Chat

// src/components/ChatView.tsx
export function ChatView(props: Chat): JSX.Element
```

`readNdjson`: decode with one `TextDecoder` in stream mode, split on `\n`, skip blank lines, parse each line, and parse the final line when the stream ends without `\n`.

`splitCitations`: match `[n]` and `[n, m, ...]`. Each number becomes its own element. Text between markers stays as strings. Example: `"A [1]. B [2, 3]."` gives `["A ", 1, ". B ", 2, 3, "."]`.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| HTTP error before the stream (`EMPTY_LIBRARY` 409, `LLM_UNAVAILABLE` 503, `EMPTY_QUESTION`/`QUESTION_TOO_LONG` 400, 422) | `askStream` throws `errorFrom(res)`; turn goes to `error`. | `AkitaError` | nothing |
| `{"type":"error"}` event mid-stream (`LLM_TIMEOUT`, `LLM_UNAVAILABLE`) | Throw `AkitaError(200, code, message)`; turn goes to `error`; the streamed text is dropped. | `AkitaError` | nothing |
| Stream ends with no `done` and no `error` | Throw `AkitaError(200, "STREAM_ENDED", "The answer stream ended early.")`. | `AkitaError` | nothing |
| A line that is not valid JSON | Throw `AkitaError(200, "BAD_STREAM", "The server sent an unreadable answer.")`. | `AkitaError` | nothing |
| `fetch` throws (server down) | `AkitaError(0, "NETWORK", ...)` as in frontend-shell. | `AkitaError` | nothing |
| Abort from `reset()` (logout) | The `AbortError` is swallowed. No state update after reset. | none | nothing |
| Unknown event `type` (for example `progress`) | Ignore it. | none | nothing |
| `[n]` with no source `n` | Plain text, not a button. | none | nothing |

## Out of scope for this component

- A Stop button, a `k` selector, multiple conversations, persistence across reloads.
- Markdown rendering of the answer.
- Per-paper questions.
- Any backend edit.

## Acceptance

```
QA_ROWS:      AF-2, AF-3, AF-4, AF-5, AF-6, AF-7, AF-11, SF-1, SF-2, SF-3, SF-4, SF-7, SF-8
TEST_CMD:     bun run --cwd demo/frontend lint && bun run --cwd demo/frontend test && bun run --cwd demo/frontend build
DONE_WHEN:    tsc is clean, bun test passes with the SF rows of this component, and the build passes.
```

## Notes for the implementer

- `done.answer` replaces the streamed text because the backend holds back a 60-character tail while it scrubs names (demo spec section 8). The two texts can differ at the end.
- Sources arrive only with `done`, so citation buttons exist only after `done` (DF-4).
- Ollama serves one answer at a time. A second tab that asks at the same time waits behind the first one. This is accepted.
- Test `askStream` with a stubbed `globalThis.fetch` that returns `new Response(readableStream)`. Restore it after each test.
