"""
test_manifest.py — Integration tests for ingestion tracking and pruning.

Runs against a real Postgres. Covers the prune safety threshold, which exists
because a partially readable corpus directory is indistinguishable, from
inside prune(), from a genuine mass deletion.
"""

from __future__ import annotations

import pytest

from akita.exceptions import IndexMismatchError
from akita.manifest import (
    IngestManifest,
    check_index_compatible,
    expected_index_metadata,
    index_mismatches,
    read_index_metadata,
    write_index_metadata,
)
from akita.storage import upsert_document
from tests.conftest import fake_embeddings, make_chunks


def _index(manifest: IngestManifest, doc_id: str, source_path: str, chunks: int = 2) -> None:
    """Index one fake document.

    Args:
        manifest: Open manifest against a clean database.
        doc_id: Twelve-character document hash.
        source_path: Path relative to the corpus root.
        chunks: Number of chunks to generate.
    """
    upsert_document(
        manifest.connection,
        doc_id,
        source_path,
        make_chunks(doc_id, chunks),
        fake_embeddings(chunks),
    )


def test_is_ingested_reflects_writes(manifest: IngestManifest) -> None:
    """A document is unknown before indexing and known after."""
    assert manifest.is_ingested("000000000000") is False
    _index(manifest, "000000000000", "paper.pdf")
    assert manifest.is_ingested("000000000000") is True


def test_forget_removes_document_and_chunks(manifest: IngestManifest) -> None:
    """forget() drops the manifest row and cascades to the chunks."""
    _index(manifest, "000000000000", "paper.pdf", chunks=4)
    manifest.forget("000000000000")

    assert manifest.is_ingested("000000000000") is False
    count = manifest.connection.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert count == 0


def test_prune_removes_absent_documents(manifest: IngestManifest) -> None:
    """A document whose source file is gone is deleted."""
    for i, name in enumerate(["a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"]):
        _index(manifest, f"{i:012d}", name)

    assert manifest.prune({"a.pdf", "b.pdf", "c.pdf", "d.pdf"}) == 1
    assert manifest.is_ingested("000000000004") is False


def test_prune_is_a_noop_when_nothing_is_missing(manifest: IngestManifest) -> None:
    """Every file still present means nothing to delete."""
    for i, name in enumerate(["a.pdf", "b.pdf", "c.pdf"]):
        _index(manifest, f"{i:012d}", name)

    assert manifest.prune({"a.pdf", "b.pdf", "c.pdf"}) == 0


def test_prune_refuses_mass_deletion(manifest: IngestManifest) -> None:
    """Above the threshold, prune raises and deletes nothing."""
    for i in range(10):
        _index(manifest, f"{i:012d}", f"{i}.pdf")

    with pytest.raises(RuntimeError, match="threshold"):
        manifest.prune({"0.pdf"})

    remaining = manifest.connection.execute(
        "SELECT count(*) FROM ingested_documents"
    ).fetchone()[0]
    assert remaining == 10


def test_force_bypasses_the_threshold(manifest: IngestManifest) -> None:
    """An intended mass deletion goes through when forced."""
    for i in range(10):
        _index(manifest, f"{i:012d}", f"{i}.pdf")

    assert manifest.prune({"0.pdf"}, force=True) == 9


def test_prune_cascades_to_chunks(manifest: IngestManifest) -> None:
    """Pruning a document removes its chunks via the foreign key cascade.

    prune() deletes only from ingested_documents; the chunk removal is the
    database's doing. This asserts the cascade is in place.
    """
    for i, name in enumerate(["keep.pdf", "drop.pdf"]):
        _index(manifest, f"{i:012d}", name, chunks=3)

    manifest.prune({"keep.pdf"}, force=True)

    remaining = manifest.connection.execute(
        "SELECT doc_id, count(*) FROM chunks GROUP BY doc_id"
    ).fetchall()
    assert remaining == [("000000000000", 3)]


def test_subdirectories_are_distinct_documents(manifest: IngestManifest) -> None:
    """Two files sharing a name in different folders are not the same document.

    This is why source_path holds the relative path rather than the bare
    filename: with the filename alone, one of these would silently replace
    the other.
    """
    _index(manifest, "000000000000", "cervai/methods.pdf")
    _index(manifest, "000000000001", "general/methods.pdf")

    count = manifest.connection.execute(
        "SELECT count(*) FROM ingested_documents"
    ).fetchone()[0]
    assert count == 2

    assert manifest.prune({"cervai/methods.pdf"}, force=True) == 1
    assert manifest.is_ingested("000000000000") is True


def test_relocate_moves_the_record(manifest: IngestManifest) -> None:
    """A renamed file keeps its document and chunks under the new path."""
    _index(manifest, "000000000000", "old.pdf", chunks=3)
    manifest.relocate("000000000000", "new.pdf")

    assert manifest.stored_path("000000000000") == "new.pdf"
    chunks = manifest.connection.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert chunks == 3


def test_relocate_replaces_stale_holder_of_the_path(manifest: IngestManifest) -> None:
    """The document that held the new path is stale and is removed."""
    _index(manifest, "000000000000", "a.pdf")
    _index(manifest, "000000000001", "b.pdf")
    manifest.relocate("000000000000", "b.pdf")

    assert manifest.stored_path("000000000000") == "b.pdf"
    assert manifest.is_ingested("000000000001") is False


def test_empty_index_has_no_mismatch(manifest: IngestManifest) -> None:
    """A new database accepts any model."""
    assert index_mismatches(manifest.connection) == []


def test_chunks_without_metadata_are_a_mismatch(manifest: IngestManifest) -> None:
    """An index from before the metadata record has an unknown model."""
    _index(manifest, "000000000000", "paper.pdf")
    assert index_mismatches(manifest.connection) != []
    with pytest.raises(IndexMismatchError):
        check_index_compatible(manifest.connection)


def test_written_metadata_matches(manifest: IngestManifest) -> None:
    """After a recorded run, the index agrees with the code."""
    _index(manifest, "000000000000", "paper.pdf")
    write_index_metadata(manifest.connection)

    assert read_index_metadata(manifest.connection) == expected_index_metadata()
    check_index_compatible(manifest.connection)


def test_other_model_is_a_mismatch(manifest: IngestManifest) -> None:
    """Vectors from another model of the same dimension are detected."""
    _index(manifest, "000000000000", "paper.pdf")
    write_index_metadata(manifest.connection)
    manifest.connection.execute(
        "UPDATE index_metadata SET value = 'BAAI/bge-m3' WHERE key = 'embedding_model'"
    )

    problems = index_mismatches(manifest.connection)
    assert len(problems) == 1
    assert "embedding_model" in problems[0]
