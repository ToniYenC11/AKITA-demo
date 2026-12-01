// "1 page", "2 pages".
export const count = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

// KB (one decimal) below 1 MB, else MB.
export const fileSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1024 / 1024).toFixed(2)} MB`;
