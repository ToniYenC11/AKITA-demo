import { describe, expect, test } from 'bun:test';
import { mockRequest } from './mockServer';

describe('mockRequest (SF-5)', () => {
  for (const [method, path] of [
    ['GET', '/api/documents'],
    ['POST', '/api/documents'],
    ['POST', '/api/documents/stream'],
    ['POST', '/api/ask'],
    ['POST', '/api/ask/stream'],
    ['GET', '/api/health'],
  ]) {
    test(`never matches ${method} ${path}`, () => {
      expect(mockRequest(method, path)).toBeNull();
    });
  }
});

describe('mockRequest kiosk paths', () => {
  test('logs in seed student 1234 / PARKER', () => {
    const res = mockRequest('POST', '/api/auth/login', { username: '1234', password: 'PARKER', isAdmin: false });
    expect(res?.status).toBe(200);
    expect((res?.body as { user: { role: string } }).user.role).toBe('student');
  });

  test('logs in admin admin_group2 / 7654', () => {
    const res = mockRequest('POST', '/api/auth/login', { username: 'admin_group2', password: '7654', isAdmin: true });
    expect(res?.status).toBe(200);
    expect((res?.body as { user: { role: string } }).user.role).toBe('admin');
  });

  test('rejects a bad admin code with 401 and an error text', () => {
    const res = mockRequest('POST', '/api/auth/login', { username: 'admin_group2', password: '0000', isAdmin: true });
    expect(res?.status).toBe(401);
    expect(typeof (res?.body as { error: string }).error).toBe('string');
  });

  test('stores bookmarks as document ids', () => {
    mockRequest('POST', '/api/user/u1/bookmarks', { manuscriptId: 'doc1' });
    expect(mockRequest('GET', '/api/user/u1/bookmarks')?.body).toEqual({ bookmarks: ['doc1'] });
    mockRequest('DELETE', '/api/user/u1/bookmarks/doc1');
    expect(mockRequest('GET', '/api/user/u1/bookmarks')?.body).toEqual({ bookmarks: [] });
  });

  test('prints from the body fields and lowers the paper count', () => {
    const before = (mockRequest('GET', '/api/printer/status')?.body as { printerStatus: { paperTray: { sheetCount: number } } })
      .printerStatus.paperTray.sheetCount;
    const res = mockRequest('POST', '/api/user/u2/print', { manuscriptId: 'd', manuscriptTitle: 'Paper', pages: 4 });
    expect(res?.status).toBe(200);
    const prints = mockRequest('GET', '/api/user/u2/prints')?.body as { prints: { manuscriptTitle: string; pages: number }[] };
    expect(prints.prints[0].manuscriptTitle).toBe('Paper');
    expect(prints.prints[0].pages).toBe(4);
    const after = (mockRequest('GET', '/api/printer/status')?.body as { printerStatus: { paperTray: { sheetCount: number } } })
      .printerStatus.paperTray.sheetCount;
    expect(after).toBe(before - 4);
  });

  test('returns 404 for an unknown kiosk path', () => {
    expect(mockRequest('GET', '/api/admin/nothing')?.status).toBe(404);
  });

  test('returns null for a path outside the prefix list', () => {
    expect(mockRequest('POST', '/api/manuscripts/search')).toBeNull();
  });
});
