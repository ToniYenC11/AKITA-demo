"""
test_pipeline.py — Tests for document identity and the skip path.

The skip path returns before parsing, so these tests need no converter and no
models. Fake PDFs are plain bytes: only their hash matters here.
"""

from __future__ import annotations

from pathlib import Path

from akita.chunking import parent_id_for
from akita.corpus import source_path_of
from akita.ingest import pdf_id
from akita.manifest import IngestManifest
from akita.pipeline import ingest_document
from akita.storage import upsert_document
from tests.conftest import fake_embeddings, make_chunks

SHA256_HEX_LEN = 64


def _write_pdf(root: Path, name: str, content: bytes) -> Path:
    """Create a fake PDF and return its path."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _index_as(manifest: IngestManifest, pdf: Path, source_path: str) -> str:
    """Index a fake PDF under a given path."""
    doc_id = pdf_id(pdf)
    upsert_document(
        manifest.connection, doc_id, source_path,
        make_chunks(doc_id, 2), fake_embeddings(2),
    )
    return doc_id


def test_pdf_id_is_the_full_digest(tmp_path: Path) -> None:
    """The ID keeps all 256 bits of the hash."""
    pdf = _write_pdf(tmp_path, "a.pdf", b"paper")
    assert len(pdf_id(pdf)) == SHA256_HEX_LEN


def test_source_path_is_relative_posix(tmp_path: Path) -> None:
    """Subdirectories are kept, with forward slashes."""
    pdf = _write_pdf(tmp_path, "cervai/methods.pdf", b"paper")
    assert source_path_of(pdf, tmp_path) == "cervai/methods.pdf"


def test_headingless_chunk_is_its_own_parent() -> None:
    """Front matter does not merge into one section."""
    assert parent_id_for("doc", "doc:00000", ()) == "doc:00000"
    assert parent_id_for("doc", "doc:00001", ()) == "doc:00001"


def test_siblings_share_a_parent() -> None:
    """Chunks under the same heading expand together."""
    first = parent_id_for("doc", "doc:00002", ("2 Methods",))
    second = parent_id_for("doc", "doc:00003", ("2 Methods",))
    assert first == second != "doc:00002"


def test_renamed_file_is_relocated(manifest: IngestManifest, tmp_path: Path) -> None:
    """A rename keeps the vectors and records the new path."""
    pdf = _write_pdf(tmp_path, "new.pdf", b"paper")
    doc_id = _index_as(manifest, pdf, "old.pdf")

    assert ingest_document(pdf, tmp_path, None, manifest) == 0
    assert manifest.stored_path(doc_id) == "new.pdf"


def test_duplicate_content_keeps_its_record(manifest: IngestManifest, tmp_path: Path) -> None:
    """Two files with one content do not take the record from each other."""
    first = _write_pdf(tmp_path, "a.pdf", b"paper")
    second = _write_pdf(tmp_path, "b.pdf", b"paper")
    doc_id = _index_as(manifest, first, "a.pdf")

    assert ingest_document(second, tmp_path, None, manifest) == 0
    assert manifest.stored_path(doc_id) == "a.pdf"


def test_dry_run_does_not_relocate(manifest: IngestManifest, tmp_path: Path) -> None:
    """A dry run writes nothing, including a path change."""
    pdf = _write_pdf(tmp_path, "new.pdf", b"paper")
    doc_id = _index_as(manifest, pdf, "old.pdf")

    ingest_document(pdf, tmp_path, None, manifest, dry_run=True)
    assert manifest.stored_path(doc_id) == "old.pdf"
