import { afterEach, describe, expect, test } from 'bun:test';
import { AkitaError, errorFrom, listDocuments, pdfUrl, uploadDocument } from './akita';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('errorFrom (SF-6)', () => {
  test('maps detail.code and detail.message', async () => {
    const err = await errorFrom(jsonResponse(409, { detail: { code: 'DUPLICATE', message: 'Already in the library.' } }));
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(409);
    expect(err.code).toBe('DUPLICATE');
    expect(err.message).toBe('Already in the library.');
  });

  test('maps a 422 list detail to HTTP_422', async () => {
    const err = await errorFrom(jsonResponse(422, { detail: [{ loc: ['query', 'filename'], msg: 'field required' }] }));
    expect(err.status).toBe(422);
    expect(err.code).toBe('HTTP_422');
    expect(err.message).toBe('Request failed (422)');
  });

  test('maps a non-JSON body to HTTP_<status>', async () => {
    const err = await errorFrom(new Response('Internal Server Error', { status: 500 }));
    expect(err.code).toBe('HTTP_500');
    expect(err.message).toBe('Request failed (500)');
  });
});

describe('akita calls', () => {
  test('listDocuments returns .documents', async () => {
    const doc = { id: 'a', title: 'T', filename: 'f.pdf', pages: 3, chunks: 9, added_at: '2026-10-04T09:12:33Z' };
    globalThis.fetch = (async () => jsonResponse(200, { documents: [doc] })) as unknown as typeof fetch;
    expect(await listDocuments()).toEqual([doc]);
  });

  test('a fetch that throws becomes NETWORK with status 0', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('Failed to fetch');
    }) as unknown as typeof fetch;
    const err = await listDocuments().catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(0);
    expect(err.code).toBe('NETWORK');
    expect(err.message).toBe('Cannot reach the AKITA server. Is it running on port 5002?');
  });

  test('a 2xx non-JSON body becomes BAD_RESPONSE', async () => {
    globalThis.fetch = (async () =>
      new Response('<!doctype html><html></html>', { status: 200, headers: { 'Content-Type': 'text/html' } })) as unknown as typeof fetch;
    const err = await listDocuments().catch((e) => e);
    expect(err).toBeInstanceOf(AkitaError);
    expect(err.status).toBe(200);
    expect(err.code).toBe('BAD_RESPONSE');
    expect(err.message).toBe('The server sent an unreadable response.');
  });

  test('uploadDocument sends raw PDF bytes with encoded filename and title', async () => {
    let seenUrl = '';
    let seenInit: RequestInit | undefined;
    globalThis.fetch = (async (url: string, init?: RequestInit) => {
      seenUrl = url;
      seenInit = init;
      return jsonResponse(201, { id: 'b', title: 'A & B', filename: 'x y.pdf', pages: 1, chunks: 1, added_at: 'z' });
    }) as unknown as typeof fetch;
    const file = new File(['%PDF-1.4'], 'x y.pdf', { type: 'application/pdf' });
    const doc = await uploadDocument(file, 'A & B');
    expect(doc.id).toBe('b');
    expect(seenUrl).toBe('/api/documents?filename=x%20y.pdf&title=A%20%26%20B');
    expect(seenInit?.method).toBe('POST');
    expect((seenInit?.headers as Record<string, string>)['Content-Type']).toBe('application/pdf');
    expect(seenInit?.body).toBe(file);
  });

  test('uploadDocument omits an empty title', async () => {
    let seenUrl = '';
    globalThis.fetch = (async (url: string) => {
      seenUrl = url;
      return jsonResponse(201, {});
    }) as unknown as typeof fetch;
    await uploadDocument(new File(['%PDF'], 'a.pdf'), '  ');
    expect(seenUrl).toBe('/api/documents?filename=a.pdf');
  });

  test('uploadDocument rejects a file over 100 MB without a request', async () => {
    let called = false;
    globalThis.fetch = (async () => {
      called = true;
      return jsonResponse(201, {});
    }) as unknown as typeof fetch;
    const big = { name: 'big.pdf', size: 104_857_601 } as File;
    const err = await uploadDocument(big).catch((e) => e);
    expect(called).toBe(false);
    expect(err.code).toBe('TOO_LARGE');
    expect(err.message).toBe('The file is larger than 100 MB.');
  });
});

describe('pdfUrl', () => {
  test('opens the cited page and escapes the id', () => {
    expect(pdfUrl('3f9a1c0b7d2e', 4)).toBe('/api/documents/3f9a1c0b7d2e/pdf#page=4');
    expect(pdfUrl('a/b', 1)).toBe('/api/documents/a%2Fb/pdf#page=1');
  });
});
