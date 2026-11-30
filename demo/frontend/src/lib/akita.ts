// The only module that calls an AKITA endpoint.

export interface LibraryDocument {
  id: string;
  title: string;
  filename: string;
  pages: number;
  chunks: number;
  added_at: string;
}

export interface Source {
  n: number;
  document_id: string;
  title: string;
  section: string | null;
  page: number;
  score: number;
  cited: boolean;
  snippet: string;
}

export interface AskDone {
  answer: string;
  sources: Source[];
  model: string;
}

export interface Health {
  status: string;
  documents: number;
  chunks: number;
  llm: string;
  llm_ready: boolean;
}

const MAX_UPLOAD_BYTES = 104_857_600; // same as the backend MAX_BYTES

// Status 0 means no HTTP response.
export class AkitaError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'AkitaError';
    this.status = status;
    this.code = code;
  }
}

// Builds an AkitaError from an error response.
export async function errorFrom(res: Response): Promise<AkitaError> {
  const detail = await res.json().then((body) => body?.detail, () => undefined);
  if (typeof detail?.code === 'string' && typeof detail?.message === 'string') {
    return new AkitaError(res.status, detail.code, detail.message);
  }
  return new AkitaError(res.status, `HTTP_${res.status}`, `Request failed (${res.status})`);
}

const NETWORK_MESSAGE = 'Cannot reach the AKITA server. Is it running on port 5002?';

const isAbort = (e: unknown) => e instanceof Error && e.name === 'AbortError';

// fetch; a failure or non-2xx is AkitaError.
async function send(url: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    if (isAbort(e)) throw e;
    throw new AkitaError(0, 'NETWORK', NETWORK_MESSAGE);
  }
  if (!res.ok) throw await errorFrom(res);
  return res;
}

// JSON request; every failure is AkitaError.
async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await send(url, init);
  try {
    return (await res.json()) as T;
  } catch {
    throw new AkitaError(res.status, 'BAD_RESPONSE', 'The server sent an unreadable response.');
  }
}

// GET /api/documents, newest first.
export async function listDocuments(): Promise<LibraryDocument[]> {
  return (await request<{ documents: LibraryDocument[] }>('/api/documents')).documents;
}

// POST /api/documents with the raw PDF bytes.
export async function uploadDocument(file: File, title?: string): Promise<LibraryDocument> {
  if (file.size > MAX_UPLOAD_BYTES) {
    throw new AkitaError(413, 'TOO_LARGE', 'The file is larger than 100 MB.');
  }
  let url = `/api/documents?filename=${encodeURIComponent(file.name)}`;
  if (title?.trim()) url += `&title=${encodeURIComponent(title.trim())}`;
  return request<LibraryDocument>(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: file,
  });
}

// URL of the original PDF, opened at one page.
export function pdfUrl(documentId: string, page: number): string {
  return `/api/documents/${encodeURIComponent(documentId)}/pdf#page=${page}`;
}

// GET /api/health.
export async function health(): Promise<Health> {
  return request<Health>('/api/health');
}

// Yields one parsed object per NDJSON line.
export async function* readNdjson(body: ReadableStream<Uint8Array>): AsyncGenerator<unknown> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parse = (line: string) => {
    try {
      return JSON.parse(line);
    } catch {
      throw new AkitaError(200, 'BAD_STREAM', 'The server sent an unreadable answer.');
    }
  };
  let buf = '';
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (e) {
        if (isAbort(e)) throw e;
        throw new AkitaError(0, 'NETWORK', NETWORK_MESSAGE);
      }
      if (chunk.done) break;
      buf += decoder.decode(chunk.value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop() ?? '';
      for (const line of lines) if (line.trim()) yield parse(line);
    }
    buf += decoder.decode();
    if (buf.trim()) yield parse(buf);
  } finally {
    await reader.cancel().catch(() => {});
  }
}

// POST /api/ask/stream; resolves on done.
export async function askStream(
  question: string,
  onToken: (text: string) => void,
  signal?: AbortSignal,
): Promise<AskDone> {
  const res = await send('/api/ask/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, k: 5 }),
    signal,
  });
  if (!res.body) throw new AkitaError(200, 'STREAM_ENDED', 'The answer stream ended early.');
  for await (const ev of readNdjson(res.body)) {
    const e = ev as { type?: string; text?: string; code?: string; message?: string } & AskDone;
    if (e.type === 'token' && typeof e.text === 'string') onToken(e.text);
    else if (e.type === 'error') throw new AkitaError(200, e.code ?? 'HTTP_200', e.message ?? 'The request failed.');
    else if (e.type === 'done') {
      if (typeof e.answer !== 'string' || !Array.isArray(e.sources)) {
        throw new AkitaError(200, 'BAD_STREAM', 'The server sent an unreadable answer.');
      }
      return { answer: e.answer, sources: e.sources, model: e.model };
    }
  }
  throw new AkitaError(200, 'STREAM_ENDED', 'The answer stream ended early.');
}
