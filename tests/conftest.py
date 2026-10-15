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

from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest
from dotenv import load_dotenv

from akita.chunking import Chunk
from akita.config import TEST_DATABASE_VAR, get_dsn
from akita.embedding import EMBEDDING_DIM
from akita.manifest import IngestManifest


SCHEMA_PATH = Path(__file__).resolve().parent.parent / "akita" / "schema.sql"

TEST_DB_SUFFIX = "_test"

load_dotenv()

@pytest.fixture
def clean_db() -> str:
    """Return a DSN pointing at a database with an empty, current schema.

    Refuses any database whose name does not end in _test: this fixture drops
    tables, and a mistyped environment would otherwise destroy a real index.

    Returns:
        The test DSN.

    Raises:
        RuntimeError: If POSTGRES_TEST_DB is unset or names a non-test database.
    """
    dsn = get_dsn(TEST_DATABASE_VAR)

    database = urlparse(dsn).path.lstrip("/")
    if not database.endswith(TEST_DB_SUFFIX):
        raise RuntimeError(
            f"Refusing to run against database {database!r}: "
            f"the name must end in {TEST_DB_SUFFIX!r}."
        )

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
