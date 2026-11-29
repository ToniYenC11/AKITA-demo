import { afterEach, describe, expect, test } from 'bun:test';
import { AkitaError, askStream, readNdjson } from './akita';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

const enc = new TextEncoder();

function streamOf(chunks: Array<string | Uint8Array>): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(c) {
      for (const ch of chunks) c.enqueue(typeof ch === 'string' ? enc.encode(ch) : ch);
      c.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>): Promise<unknown[]> {
  const out: unknown[] = [];
  for await (const v of readNdjson(body)) out.push(v);
  return out;
}

function stubStream(chunks: string[], seen?: { url?: string; init?: RequestInit }) {
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    if (seen) Object.assign(seen, { url, init });
    return new Response(streamOf(chunks), { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } });
  }) as unknown as typeof fetch;
}

const source = { n: 1, document_id: 'd1', title: 'T', section: null, page: 2, score: 0.7, cited: true, snippet: 's' };

describe('readNdjson', () => {
  test('SF-1: two lines across three chunks, one split mid-line, yield two objects', async () => {
    const out = await collect(streamOf(['{"a":', '1}\n{"b"', ':2}\n']));
    expect(out).toEqual([{ a: 1 }, { b: 2 }]);
  });

  test('SF-2: a multi-byte character split across chunks decodes intact', async () => {
    const bytes = enc.encode('{"t":"é—✓"}\n');
    const out = await collect(streamOf([bytes.slice(0, 7), bytes.slice(7)]));
    expect(out).toEqual([{ t: 'é—✓' }]);
  });

  test('SF-2: a final line with no newline is parsed', async () => {
    const out = await collect(streamOf(['{"a":1}\n\n{"b":2}']));
    expect(out).toEqual([{ a: 1 }, { b: 2 }]);
  });

  test('a line that is not JSON throws BAD_STREAM', async () => {
    const err = await collect(streamOf(['{"a":1}\nnot json\n'])).catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.code).toBe('BAD_STREAM');
    expect(err.message).toBe('The server sent an unreadable answer.');
  });
});

describe('askStream', () => {
  test('SF-7: tokens call onToken in order, done resolves, progress is ignored', async () => {
    const seen: { url?: string; init?: RequestInit } = {};
    stubStream(
      [
        '{"type":"progress","stage":"search"}\n',
        '{"type":"token","text":"Hello "}\n{"type":"tok',
        'en","text":"world [1]."}\n',
        JSON.stringify({ type: 'done', answer: 'Hello world [1].', sources: [source], model: 'm' }) + '\n',
      ],
      seen,
    );
    const tokens: string[] = [];
    const done = await askStream('Why?', (t) => tokens.push(t));
    expect(tokens).toEqual(['Hello ', 'world [1].']);
    expect(done).toEqual({ answer: 'Hello world [1].', sources: [source], model: 'm' });
    expect(seen.url).toBe('/api/ask/stream');
    expect(seen.init?.method).toBe('POST');
    expect(JSON.parse(String(seen.init?.body))).toEqual({ question: 'Why?', k: 5 });
  });

  test('SF-3: an error event mid-stream throws AkitaError with its code', async () => {
    stubStream(['{"type":"token","text":"Hi"}\n', '{"type":"error","code":"LLM_TIMEOUT","message":"Too slow."}\n']);
    const err = await askStream('q', () => {}).catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(200);
    expect(err.code).toBe('LLM_TIMEOUT');
    expect(err.message).toBe('Too slow.');
  });

  test('SF-3: a stream with no done throws STREAM_ENDED', async () => {
    stubStream(['{"type":"token","text":"Hi"}\n']);
    const err = await askStream('q', () => {}).catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.code).toBe('STREAM_ENDED');
    expect(err.message).toBe('The answer stream ended early.');
  });

  test('SF-3: a 409 JSON detail throws EMPTY_LIBRARY with the server message', async () => {
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: { code: 'EMPTY_LIBRARY', message: 'Add a PDF first.' } }), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      })) as unknown as typeof fetch;
    const err = await askStream('q', () => {}).catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(409);
    expect(err.code).toBe('EMPTY_LIBRARY');
    expect(err.message).toBe('Add a PDF first.');
  });

  test('SF-8: a fetch that throws gives status 0 NETWORK', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('Failed to fetch');
    }) as unknown as typeof fetch;
    const err = await askStream('q', () => {}).catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(0);
    expect(err.code).toBe('NETWORK');
  });

  test('an abort rejects with AbortError, not NETWORK', async () => {
    globalThis.fetch = (async (_url: string, init?: RequestInit) => {
      if (init?.signal?.aborted) throw new DOMException('The operation was aborted.', 'AbortError');
      return new Response(streamOf([]));
    }) as unknown as typeof fetch;
    const ctrl = new AbortController();
    ctrl.abort();
    const err = await askStream('q', () => {}, ctrl.signal).catch((e) => e);
    expect(err.name).toBe('AbortError');
  });

  test('the stream is cancelled after a done event', async () => {
    let cancelled = false;
    const line = JSON.stringify({ type: 'done', answer: 'a', sources: [], model: 'm' }) + '\n';
    globalThis.fetch = (async () =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(c) {
            c.enqueue(enc.encode(line));
          },
          cancel() {
            cancelled = true;
          },
        }),
      )) as unknown as typeof fetch;
    await askStream('q', () => {});
    expect(cancelled).toBe(true);
  });

  test('an AbortError after the first token is rethrown, not NETWORK', async () => {
    globalThis.fetch = (async () =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(c) {
            c.enqueue(enc.encode('{"type":"token","text":"Hi"}\n'));
          },
          pull(c) {
            c.error(new DOMException('The operation was aborted.', 'AbortError'));
          },
        }),
      )) as unknown as typeof fetch;
    const tokens: string[] = [];
    const err = await askStream('q', (t) => tokens.push(t)).catch((e) => e);
    expect(tokens).toEqual(['Hi']);
    expect(err.name).toBe('AbortError');
    expect(err).not.toBeInstanceOf(AkitaError);
  });

  test('a done event without answer or sources throws BAD_STREAM', async () => {
    for (const done of [{ type: 'done', sources: [], model: 'm' }, { type: 'done', answer: 'a', model: 'm' }]) {
      stubStream([JSON.stringify(done) + '\n']);
      const err = await askStream('q', () => {}).catch((e) => e);
      expect(err).toBeInstanceOf(AkitaError);
      expect(err.code).toBe('BAD_STREAM');
      expect(err.message).toBe('The server sent an unreadable answer.');
    }
  });
});
