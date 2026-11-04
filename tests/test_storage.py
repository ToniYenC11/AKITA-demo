from __future__ import annotations

import psycopg
import pytest

from akita.embedding import EMBEDDING_DIM
from akita.manifest import IngestManifest
from akita.storage import upsert_document
from tests.conftest import fake_embeddings, make_chunks


def test_reingest_removes_surplus_chunks(manifest):
    """A document yielding fewer chunks must not leave orphans behind."""
    doc_id = "aaaaaaaaaaaa"
    upsert_document(manifest.connection, doc_id, "paper.pdf",
                    make_chunks(doc_id, 10), fake_embeddings(10))
    upsert_document(manifest.connection, doc_id, "paper.pdf",
                    make_chunks(doc_id, 4), fake_embeddings(4))

    count = manifest.connection.execute(
        "SELECT count(*) FROM chunks WHERE doc_id = %s", (doc_id,)
    ).fetchone()[0]
    assert count == 4


def test_changed_file_supersedes_old_version(manifest):
    """Same path, new content: the stale document and its chunks must go."""
    upsert_document(manifest.connection, "aaaaaaaaaaaa", "paper.pdf",
                    make_chunks("aaaaaaaaaaaa", 5), fake_embeddings(5))
    upsert_document(manifest.connection, "bbbbbbbbbbbb", "paper.pdf",
                    make_chunks("bbbbbbbbbbbb", 5), fake_embeddings(5))

    rows = manifest.connection.execute(
        "SELECT doc_id FROM ingested_documents WHERE source_path = %s", ("paper.pdf",)
    ).fetchall()
    assert rows == [("bbbbbbbbbbbb",)]

    orphans = manifest.connection.execute(
        "SELECT count(*) FROM chunks WHERE doc_id = %s", ("aaaaaaaaaaaa",)
    ).fetchone()[0]
    assert orphans == 0


def test_manifest_and_chunks_agree(manifest):
    """chunk_count must equal the number of rows actually written."""
    doc_id = "cccccccccccc"
    upsert_document(manifest.connection, doc_id, "paper.pdf",
                    make_chunks(doc_id, 7), fake_embeddings(7))

    mismatches = manifest.connection.execute(
        "SELECT d.doc_id FROM ingested_documents d JOIN chunks c USING (doc_id) "
        "GROUP BY d.doc_id, d.chunk_count HAVING d.chunk_count <> count(*)"
    ).fetchall()
    assert mismatches == []


def test_misaligned_embeddings_rejected(manifest):
    """A length mismatch must raise rather than write partial rows."""
    doc_id = "dddddddddddd"
    with pytest.raises(ValueError):
        upsert_document(manifest.connection, doc_id, "paper.pdf",
                        make_chunks(doc_id, 5), fake_embeddings(3))

    count = manifest.connection.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert count == 0


def test_failed_write_leaves_nothing(manifest):
    """A failure mid-transaction must roll back the manifest row too."""
    doc_id = "eeeeeeeeeeee"
    chunks = make_chunks(doc_id, 3)
    bad = [[0.0] * (EMBEDDING_DIM - 1)]  # wrong dimension, rejected by Postgres

    with pytest.raises(psycopg.Error):
        upsert_document(manifest.connection, doc_id, "paper.pdf",
                        chunks[:1], bad)

    manifest.connection.rollback()
    assert manifest.is_ingested(doc_id) is False

def test_writes_survive_close(clean_db: str) -> None:
    # Writes must be visible after the manifest closes
    with IngestManifest(clean_db) as manifest:
        manifest.is_ingested("000000000000")
        upsert_document(
            manifest.connection, "000000000000", "paper.pdf",
            make_chunks("000000000000", 2), fake_embeddings(2),
        )

    with psycopg.connect(clean_db) as conn:
        count = conn.execute("SELECT count(*) FROM ingested_documents").fetchone()[0]
    assert count == 1
