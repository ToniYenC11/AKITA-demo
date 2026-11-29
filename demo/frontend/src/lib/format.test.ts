import { expect, test } from 'bun:test';
import { count, fileSize } from './format';

test('count uses the singular for 1', () => {
  expect(count(1, 'page')).toBe('1 page');
  expect(count(0, 'page')).toBe('0 pages');
  expect(count(2, 'passage')).toBe('2 passages');
});

test('fileSize shows KB below 1 MB and MB from 1 MB', () => {
  expect(fileSize(1434)).toBe('1.4 KB');
  expect(fileSize(1024 * 1024)).toBe('1.00 MB');
  expect(fileSize(3.5 * 1024 * 1024)).toBe('3.50 MB');
});
