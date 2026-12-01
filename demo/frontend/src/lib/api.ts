import { mockRequest } from './mockServer';

// Answers kiosk paths from the mock; never fetches.
export async function safeFetchJson<T = any>(url: string, options?: RequestInit): Promise<T | null> {
  const body = typeof options?.body === 'string' ? JSON.parse(options.body) : undefined;
  const res = mockRequest(options?.method ?? 'GET', url, body);
  if (!res) {
    console.error(`[API] No mock route for ${url}`);
    return null;
  }
  return res.status < 400 ? (res.body as T) : null;
}
