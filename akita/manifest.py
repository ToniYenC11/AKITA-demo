"""
manifest.py — Durable record of which documents have been indexed.

Wraps a SQLite table mapping document content hashes to ingestion outcomes, so
that a re-run skips work already done. A document is recorded only after its
chunks are durably written, making an interrupted run safe to resume.

This module does NOT parse, chunk, or store chunk content.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingested_documents (
    doc_id       TEXT PRIMARY KEY,
    filename     TEXT NOT NULL,
    chunk_count  INTEGER NOT NULL,
    ingested_at  TEXT NOT NULL
);
"""

class IngestManifest:
    """Tracks which documents have been successfully indexed.

    Usable as a context manager so the connection closes on any exit path.

    Attributes:
        path: Location of the backing SQLite file.
    """

    def __init__(self, path: Path) -> None:
        """Open the manifest, creating the file and schema if absent.

        Args:
            path: Location of the SQLite manifest file.
        """
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.execute(SCHEMA)
        self._conn.commit()
        logger.info("Manifest ready | path=%s", path)

    def __enter__(self) -> IngestManifest:
        """Return self for use in a ``with`` block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the underlying connection."""
        self.close()

    def is_ingested(self, doc_id: str) -> bool:
        """Return True if a document with this content hash was already indexed."""
        row = self._conn.execute(
            "SELECT 1 FROM ingested_documents WHERE doc_id = ?", (doc_id,)
        ).fetchone()
        return row is not None

    def record(self, doc_id: str, filename: str, chunk_count: int) -> None:
        """Mark a document as fully indexed.

        Args:
            doc_id: Content hash of the source PDF.
            filename: Source filename, for human-readable audit.
            chunk_count: Number of chunks written for this document.
        """
        self._conn.execute(
            "INSERT OR REPLACE INTO ingested_documents "
            "(doc_id, filename, chunk_count, ingested_at) VALUES (?, ?, ?, ?)",
            (doc_id, filename, chunk_count, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def forget(self, doc_id: str) -> None:
        """Remove a document's record so the next run re-processes it."""
        self._conn.execute("DELETE FROM ingested_documents WHERE doc_id = ?", (doc_id,))
        self._conn.commit()

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()