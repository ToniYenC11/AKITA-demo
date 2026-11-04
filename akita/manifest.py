"""
manifest.py — Durable record of which documents have been indexed.

Wraps the Postgres ingested_documents table, which maps document content
hashes to their source paths, so that a re-run skips work already done. A
document is recorded only after its chunks are durably written, making an
interrupted run safe to resume.

Also owns index_metadata: the embedding model the stored vectors came from.
Vectors from two models of the same dimension mix without any error, so this
record is the only thing that can detect the mismatch.

This module does NOT parse, chunk, or store chunk content.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import TracebackType
from typing import Self

import psycopg

from akita.embedding import EMBEDDING_DIM, EMBEDDING_MODEL_ID
from akita.exceptions import IndexMismatchError

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

MAX_PRUNE_FRACTION = 0.2


def expected_index_metadata() -> dict[str, str]:
    """Metadata the current code would write."""
    return {
        "embedding_model": EMBEDDING_MODEL_ID,
        "embedding_dim": str(EMBEDDING_DIM),
    }


def read_index_metadata(conn: psycopg.Connection) -> dict[str, str]:
    """Metadata stored with the index."""
    rows = conn.execute("SELECT key, value FROM index_metadata").fetchall()
    return dict(rows)


def index_mismatches(conn: psycopg.Connection) -> list[str]:
    """Describe how the index differs from the code.

    An empty index matches anything. An index with chunks but no metadata
    predates this record, so its model is unknown and counts as a mismatch.

    Args:
        conn: Open connection to the index database.

    Returns:
        One line per differing key. Empty when the index is compatible.
    """
    has_chunks = conn.execute("SELECT EXISTS (SELECT 1 FROM chunks)").fetchone()[0]
    if not has_chunks:
        return []

    stored = read_index_metadata(conn)
    if not stored:
        return ["index has chunks but no recorded embedding model"]

    return [
        f"{key}: index={stored.get(key)!r} code={value!r}"
        for key, value in expected_index_metadata().items()
        if stored.get(key) != value
    ]


def check_index_compatible(conn: psycopg.Connection) -> None:
    """Raise if the index needs a reindex.

    Raises:
        IndexMismatchError: If the stored vectors came from another model.
    """
    problems = index_mismatches(conn)
    if problems:
        raise IndexMismatchError(
            "Index is not compatible with the current embedding model: "
            + "; ".join(problems)
            + ". Run the ingest with --reindex."
        )


def write_index_metadata(conn: psycopg.Connection) -> None:
    """Record the current model as the index's model."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO index_metadata (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET "
            "value = EXCLUDED.value, updated_at = now()",
            list(expected_index_metadata().items()),
        )
    logger.info("Index metadata recorded | model=%s", EMBEDDING_MODEL_ID)


class IngestManifest:
    """Tracks which documents have been successfully indexed.

    Usable as a context manager so the connection closes on any exit path.
    The connection is in autocommit mode: each statement outside a
    ``transaction()`` block commits on its own.
    """

    def __init__(self, dsn: str) -> None:
        """Connect and create the schema if it is absent.

        Args:
            dsn: Postgres connection string from :func:`akita.config.get_dsn`.
        """
        self._conn = psycopg.connect(dsn, autocommit=True)
        self._conn.execute(SCHEMA_PATH.read_text())

        logger.info("Manifest ready")

    def __enter__(self) -> Self:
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
        return self.stored_path(doc_id) is not None

    def stored_path(self, doc_id: str) -> str | None:
        """Source path recorded for a document, if indexed."""
        row = self._conn.execute(
            "SELECT source_path FROM ingested_documents WHERE doc_id = %s", (doc_id,)
        ).fetchone()
        return row[0] if row else None

    def relocate(self, doc_id: str, source_path: str) -> None:
        """Point an indexed document at its new path.

        A row already holding the new path belongs to content that the file
        no longer has, so it is deleted first, with its chunks by cascade.

        Args:
            doc_id: Content hash of the moved document.
            source_path: Its new path, relative to the corpus root.
        """
        with self._conn.transaction():
            self._conn.execute(
                "DELETE FROM ingested_documents WHERE source_path = %s AND doc_id <> %s",
                (source_path, doc_id),
            )
            self._conn.execute(
                "UPDATE ingested_documents SET source_path = %s WHERE doc_id = %s",
                (source_path, doc_id),
            )

    def forget(self, doc_id: str) -> None:
        """Remove a document and, by cascade, all of its chunks."""
        self._conn.execute(
            "DELETE FROM ingested_documents WHERE doc_id = %s", (doc_id,)
        )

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
