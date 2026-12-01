import { afterEach, beforeEach, expect, mock, test } from 'bun:test';

// Minimal hook runtime: state slots by call order, no DOM.
let slots: unknown[] = [];
let idx = 0;
let updates = 0;
let chat: ReturnType<typeof import('./useChat').useChat>;
let useChat: typeof import('./useChat').useChat;

function render() {
  idx = 0;
  chat = useChat();
}

mock.module('react', () => ({
  useState<T>(init: T) {
    const i = idx++;
    if (!(i in slots)) slots[i] = init;
    const set = (v: T | ((p: T) => T)) => {
      updates++;
      slots[i] = typeof v === 'function' ? (v as (p: T) => T)(slots[i] as T) : v;
      render();
    };
    return [slots[i], set];
  },
  useRef<T>(init: T) {
    const i = idx++;
    if (!(i in slots)) slots[i] = { current: init };
    return slots[i];
  },
  useCallback: <T>(f: T) => f,
}));

const enc = new TextEncoder();
const realFetch = globalThis.fetch;
let streams: ReadableStreamDefaultController<Uint8Array>[] = [];

const line = (o: unknown) => enc.encode(JSON.stringify(o) + '\n');
const tick = () => new Promise((r) => setTimeout(r, 10));
const doneEv = (answer: string) => ({ type: 'done', answer, sources: [], model: 'm' });

beforeEach(async () => {
  slots = [];
  updates = 0;
  streams = [];
  ({ useChat } = await import('./useChat'));
  globalThis.fetch = (async (_u: string, init?: RequestInit) => {
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        streams.push(c);
        init?.signal?.addEventListener('abort', () => c.error(new DOMException('aborted', 'AbortError')));
      },
    });
    return new Response(body);
  }) as unknown as typeof fetch;
  render();
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

test('reset mid-stream gives no later state updates', async () => {
  chat.ask('Why?');
  await tick();
  streams[0].enqueue(line({ type: 'token', text: 'Hi' }));
  await tick();
  expect(chat.turns[0].text).toBe('Hi');
  chat.reset();
  const after = updates;
  try {
    streams[0].enqueue(line({ type: 'token', text: ' late' }));
    streams[0].enqueue(line(doneEv('late')));
  } catch {
    // the stream is already errored by the abort
  }
  await tick();
  expect(updates).toBe(after);
  expect(chat.turns).toEqual([]);
  expect(chat.busy).toBe(false);
});

test('a mid-stream error drops the streamed text and sets error', async () => {
  chat.ask('Why?');
  await tick();
  streams[0].enqueue(line({ type: 'token', text: 'Partial' }));
  streams[0].enqueue(line({ type: 'error', code: 'LLM_TIMEOUT', message: 'Too slow.' }));
  await tick();
  expect(chat.turns[0].status).toBe('error');
  expect(chat.turns[0].text).toBe('');
  expect(chat.turns[0].error).toEqual({ code: 'LLM_TIMEOUT', message: 'Too slow.' });
  expect(chat.busy).toBe(false);
});

test('retry reuses the turn id', async () => {
  chat.ask('Why?');
  await tick();
  streams[0].enqueue(line({ type: 'error', code: 'LLM_UNAVAILABLE', message: 'Offline.' }));
  await tick();
  const id = chat.turns[0].id;
  chat.retry(id);
  await tick();
  streams[1].enqueue(line(doneEv('Back [1].')));
  await tick();
  expect(chat.turns.length).toBe(1);
  expect(chat.turns[0].id).toBe(id);
  expect(chat.turns[0].status).toBe('done');
  expect(chat.turns[0].error).toBeUndefined();
});

test('done.answer replaces the token text', async () => {
  chat.ask('Why?');
  await tick();
  streams[0].enqueue(line({ type: 'token', text: 'Draft' }));
  await tick();
  expect(chat.turns[0].text).toBe('Draft');
  streams[0].enqueue(line(doneEv('Final [1].')));
  await tick();
  expect(chat.turns[0].status).toBe('done');
  expect(chat.turns[0].text).toBe('Final [1].');
});
