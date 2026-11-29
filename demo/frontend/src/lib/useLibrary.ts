import { useCallback, useEffect, useState } from 'react';
import { LibraryDocument, listDocuments } from './akita';

export interface Library {
  documents: LibraryDocument[] | null;
  error: string | null;
  reload: () => void;
}

// Loads the library; null documents = loading.
export function useLibrary(): Library {
  const [documents, setDocuments] = useState<LibraryDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    setDocuments(null);
    setError(null);
    listDocuments().then(setDocuments, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(reload, [reload]);
  return { documents, error, reload };
}
