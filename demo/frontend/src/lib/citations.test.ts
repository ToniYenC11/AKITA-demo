import { expect, test } from 'bun:test';
import { splitCitations } from './citations';

test('SF-4: splits single and grouped markers into numbers', () => {
  expect(splitCitations('A [1]. B [2, 3].')).toEqual(['A ', 1, '. B ', 2, 3, '.']);
});

test('SF-4: text with no marker gives [text]', () => {
  expect(splitCitations('No marker here.')).toEqual(['No marker here.']);
});

test('adjacent markers leave no empty strings', () => {
  expect(splitCitations('[1][2] end')).toEqual([1, 2, ' end']);
});

test('a bracket without a number stays text', () => {
  expect(splitCitations('see [a] and [1,x]')).toEqual(['see [a] and [1,x]']);
});
