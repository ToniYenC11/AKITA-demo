"""
test_retrieval.py — Tests for dense and keyword search.

Vectors are unit axes, so the expected order is known before the query runs.
"""

from __future__ import annotations

import psycopg
import pytest

from akita.chunking import Chunk
from akita.embedding import EMBEDDING_DIM
from akita.exceptions import IndexMismatchError
from akita.manifest import IngestManifest, write_index_metadata
from akita.retrieval import prepare_connection, search_dense, search_sparse
from akita.storage import upsert_document

DOC = "d" * 64


def axis(*weights: float) -> list[float]:
    """Unit vector with the given leading weights."""
    vector = list(weights) + [0.0] * (EMBEDDING_DIM - len(weights))
    norm = sum(w * w for w in vector) ** 0.5
    return [w / norm for w in vector]


def _chunk(index: int, text: str) -> Chunk:
    """A chunk with its own section."""
    chunk_id = f"{DOC}:{index:05d}"
    return Chunk(
        chunk_id=chunk_id, doc_id=DOC, parent_id=chunk_id, text=text,
        embed_text=text, heading_path=(), page_no=1,
    )


@pytest.fixture
def index(manifest: IngestManifest) -> psycopg.Connection:
    """Three chunks along three axes, ready for search."""
    chunks = [
        _chunk(0, "Dropout regularisation in convolutional networks."),
        _chunk(1, "Sensitivity of the classifier on the external test set."),
        _chunk(2, "Class imbalance handled with weighted sampling."),
    ]
    vectors = [axis(1.0), axis(0.0, 1.0), axis(0.0, 0.0, 1.0)]
    upsert_document(manifest.connection, DOC, "paper.pdf", chunks, vectors)
    write_index_metadata(manifest.connection)
    prepare_connection(manifest.connection)
    return manifest.connection


def test_dense_orders_by_similarity(index: psycopg.Connection) -> None:
    """The nearest chunk ranks first, and a plain list is accepted."""
    results = search_dense(index, axis(0.1, 1.0, 0.5), limit=3)
    assert [r.chunk_id[-1] for r in results] == ["1", "2", "0"]
    assert [r.rank for r in results] == [1, 2, 3]
    assert results[0].score > results[1].score > results[2].score


def test_ef_search_does_not_leak(index: psycopg.Connection) -> None:
    """The per-query setting ends with the query."""
    search_dense(index, axis(1.0), ef_search=123)
    assert index.execute("SHOW hnsw.ef_search").fetchone()[0] == "40"


def test_sparse_matches_terms(index: psycopg.Connection) -> None:
    """Keyword search finds exact terms that the question uses."""
    results = search_sparse(index, "class imbalance")
    assert [r.chunk_id[-1] for r in results] == ["2"]


def test_sparse_tolerates_odd_input(index: psycopg.Connection) -> None:
    """Quotes, minus signs, and bare symbols never raise."""
    assert search_sparse(index, '"external test" -dropout') != []
    assert search_sparse(index, "?? !! --") == []


def test_prepare_rejects_another_model(manifest: IngestManifest) -> None:
    """Search refuses an index built by a different embedder."""
    upsert_document(
        manifest.connection, DOC, "paper.pdf",
        [_chunk(0, "Some text long enough to keep.")], [axis(1.0)],
    )
    with pytest.raises(IndexMismatchError):
        prepare_connection(manifest.connection)
