import { afterEach, expect, spyOn, test } from 'bun:test';
import { safeFetchJson } from './api';

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

test('answers a kiosk path from the mock without fetch', async () => {
  globalThis.fetch = (() => {
    throw new Error('fetch must not run');
  }) as unknown as typeof fetch;
  const data = await safeFetchJson('/api/printer/status');
  expect(data.printerStatus.model).toContain('Epson');
});

test('returns null for a mock error status', async () => {
  const data = await safeFetchJson('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ username: 'admin_group2', password: 'bad', isAdmin: true }),
  });
  expect(data).toBeNull();
});

test('returns null and logs for a path with no mock route', async () => {
  const spy = spyOn(console, 'error').mockImplementation(() => {});
  expect(await safeFetchJson('/api/documents')).toBeNull();
  expect(spy).toHaveBeenCalledTimes(1);
  expect(String(spy.mock.calls[0][0])).toContain('/api/documents');
  spy.mockRestore();
});
