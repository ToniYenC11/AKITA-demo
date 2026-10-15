"""
manifest.py — Durable record of which documents have been indexed.

Wraps a SQLite table mapping document content hashes to ingestion outcomes, so
that a re-run skips work already done. A document is recorded only after its
chunks are durably written, making an interrupted run safe to resume.

This module does NOT parse, chunk, or store chunk content.
"""

from __future__ import annotations

import logging
import psycopg
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

MAX_PRUNE_FRACTION = 0.2

class IngestManifest:
    """Tracks which documents have been successfully indexed.

    Usable as a context manager so the connection closes on any exit path.

    Attributes:
        path: Location of the backing SQLite file.
    """

    def __init__(self, dsn: str) -> None:
        """Open the manifest, creating the file and schema if absent.

        Args:
            path: Location of the SQLite manifest file.
        """
        self._conn = psycopg.connect(dsn, autocommit=True)
        self._conn.execute(SCHEMA_PATH.read_text())
        self._conn.commit()
        
        logger.info("Manifest ready")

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

    @property
    def connection(self) -> psycopg.Connection:
        """The open connection, shared so writes can join one transaction."""
        return self._conn
    
    def is_ingested(self, doc_id: str) -> bool:
        """Return True if a document with this content hash was already indexed."""
        row = self._conn.execute(
            "SELECT 1 FROM ingested_documents WHERE doc_id = %s", (doc_id,)
        ).fetchone()
        return row is not None

    def forget(self, doc_id: str) -> None:
        """Remove a document and, by cascade, all of its chunks."""
        self._conn.execute(
            "DELETE FROM ingested_documents WHERE doc_id = %s", (doc_id,)
        )
        self._conn.commit()

    def prune(self, keep: set[str], force: bool = False) -> int:
        """Delete documents whose source file is no longer in the corpus.

        Refuses to delete more than MAX_PRUNE_FRACTION of the corpus unless
        forced. A partially mounted or partially readable data directory is far
        more likely than a genuine mass deletion, and the two are
        indistinguishable from inside this method.

        Args:
            keep: Source paths, relative to the corpus root, seen in this run.
            force: Bypass the safety threshold.

        Returns:
            Number of documents deleted. Their chunks go with them by cascade.

        Raises:
            RuntimeError: If the prune exceeds the threshold and force is unset.
                Nothing is deleted in that case.
        """
        keep_list = list(keep)

        with self._conn.transaction(), self._conn.cursor() as cur:
            total = cur.execute(
                "SELECT count(*) FROM ingested_documents"
            ).fetchone()[0]

            doomed = cur.execute(
                "SELECT count(*) FROM ingested_documents "
                "WHERE NOT (source_path = ANY(%s))",
                (keep_list,),
            ).fetchone()[0]

            if doomed == 0:
                return 0

            if not force and total and doomed / total > MAX_PRUNE_FRACTION:
                raise RuntimeError(
                    f"Prune would delete {doomed} of {total} documents "
                    f"({doomed / total:.0%}, threshold {MAX_PRUNE_FRACTION:.0%}). "
                    "Check the corpus directory is fully readable, then re-run "
                    "with --force-prune if the deletion is intended."
                )

            cur.execute(
                "DELETE FROM ingested_documents "
                "WHERE NOT (source_path = ANY(%s))",
                (keep_list,),
            )
            return cur.rowcount

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()
