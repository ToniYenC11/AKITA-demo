const MARKER = /\[(\d+(?:\s*,\s*\d+)*)\]/g;

// Splits text into strings and [n] numbers.
export function splitCitations(text: string): Array<string | number> {
  const out: Array<string | number> = [];
  let last = 0;
  for (const m of text.matchAll(MARKER)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    for (const n of m[1].split(',')) out.push(Number(n.trim()));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
