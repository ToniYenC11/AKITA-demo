"""
conftest.py — Shared fixtures for Akita integration tests.
CervAI+ | DOST-ASTI Computer Software Division

Tests run against a real Postgres, not a mock: every behaviour under test here
is database semantics — cascade deletes, transaction boundaries, unique
constraints — which a mock would assert into existence rather than verify.

Each test gets a schema-fresh database. Chunks carry fake embeddings so the
suite never loads the real model.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

from akita.chunking import Chunk
from akita.config import get_dsn
from akita.embedding import EMBEDDING_DIM
from akita.manifest import IngestManifest

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "akita" / "schema.sql"


@pytest.fixture
def clean_db() -> str:
    """Return a DSN pointing at a database with an empty, current schema.

    Drops and recreates the tables rather than truncating, so a schema change
    cannot leave a stale column behind and mask a failure.
    """
    dsn = os.environ.get("AKITA_TEST_DSN") or get_dsn()

    with psycopg.connect(dsn) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, ingested_documents, index_metadata")
        conn.execute(SCHEMA_PATH.read_text())
        conn.commit()

    return dsn


@pytest.fixture
def manifest(clean_db: str) -> IngestManifest:
    """An open manifest against a clean database."""
    with IngestManifest(clean_db) as m:
        yield m


def make_chunks(doc_id: str, count: int) -> list[Chunk]:
    """Build deterministic fake chunks for a document.

    Args:
        doc_id: Document hash to prefix chunk IDs with.
        count: How many chunks to generate.

    Returns:
        Chunks with stable IDs and a single shared parent section.
    """
    return [
        Chunk(
            chunk_id=f"{doc_id}:{i:05d}",
            doc_id=doc_id,
            parent_id=f"{doc_id}:sec:testsection",
            text=f"Chunk {i} of document {doc_id}.",
            embed_text=f"Methods\nChunk {i} of document {doc_id}.",
            heading_path=("Methods",),
            page_no=i // 3 + 1,
        )
        for i in range(count)
    ]


def fake_embeddings(count: int) -> list[list[float]]:
    """Return unit-length placeholder vectors of the configured dimension."""
    return [[1.0] + [0.0] * (EMBEDDING_DIM - 1) for _ in range(count)]
