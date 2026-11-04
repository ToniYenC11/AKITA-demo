"""
test_context.py — Tests for parent expansion, the token budget, and order.

Text lengths are chosen so that the token estimate is exact: 350 characters
are 100 tokens at CHARS_PER_TOKEN = 3.5.
"""

from __future__ import annotations

import psycopg
import pytest

from akita.chunking import Chunk
from akita.context import assemble_context
from akita.manifest import IngestManifest
from akita.query import QueryConfig
from akita.reranking import RerankedCandidate
from akita.storage import upsert_document
from tests.conftest import fake_embeddings

DOC = "c" * 64
HUNDRED_TOKENS = 350


def _chunk(index: int, parent: str | None, fill: str) -> Chunk:
    """A 100-token chunk. parent None makes it its own parent."""
    chunk_id = f"{DOC}:{index:05d}"
    return Chunk(
        chunk_id=chunk_id, doc_id=DOC,
        parent_id=f"{DOC}:sec:{parent}" if parent else chunk_id,
        text=fill * HUNDRED_TOKENS, embed_text="", heading_path=(parent or "",),
        page_no=index + 1,
    )


def _hits(*indexes: int) -> list[RerankedCandidate]:
    """Reranked candidates in the given order, best first."""
    return [
        RerankedCandidate(chunk_id=f"{DOC}:{i:05d}", text="", score=1.0,
                          rank=rank, retrieval_rank=rank)
        for rank, i in enumerate(indexes, start=1)
    ]


def _config(budget: int) -> QueryConfig:
    """Expansion on, with a token budget."""
    return QueryConfig(max_context_tokens=budget, num_ctx=budget + 4096)


@pytest.fixture
def conn(manifest: IngestManifest) -> psycopg.Connection:
    """One 300-token section (chunks 0-2) and three lone chunks (3-5)."""
    chunks = [
        _chunk(0, "methods", "a"), _chunk(1, "methods", "b"), _chunk(2, "methods", "c"),
        _chunk(3, None, "d"), _chunk(4, None, "e"), _chunk(5, None, "f"),
    ]
    upsert_document(manifest.connection, DOC, "paper.pdf", chunks, fake_embeddings(6))
    return manifest.connection


def test_section_is_expanded_when_it_fits(conn: psycopg.Connection) -> None:
    """The matched chunk brings its whole section."""
    [context] = assemble_context(conn, _hits(1), _config(1000))
    assert context.expanded is True
    assert context.text.startswith("a") and context.text.endswith("c")


def test_large_section_falls_back_to_the_chunk(conn: psycopg.Connection) -> None:
    """A section over budget still keeps the hit itself."""
    [context] = assemble_context(conn, _hits(1), _config(150))
    assert context.expanded is False
    assert set(context.text) == {"b"}


def test_siblings_are_sent_once(conn: psycopg.Connection) -> None:
    """Two hits in one expanded section give one passage."""
    contexts = assemble_context(conn, _hits(0, 2), _config(1000))
    assert [c.chunk_id[-1] for c in contexts] == ["0"]


def test_lone_chunks_do_not_merge(conn: psycopg.Connection) -> None:
    """Headingless chunks expand to themselves only."""
    contexts = assemble_context(conn, _hits(3, 4), _config(1000))
    assert [set(c.text) for c in contexts] == [{"d"}, {"e"}]


def test_best_passages_sit_at_the_edges(conn: psycopg.Connection) -> None:
    """Rank 1 leads, rank 2 closes, the rest fill the middle."""
    contexts = assemble_context(conn, _hits(3, 4, 5, 0), _config(1000))
    assert [c.chunk_id[-1] for c in contexts] == ["3", "5", "0", "4"]


def test_vanished_chunk_is_skipped(conn: psycopg.Connection) -> None:
    """A hit deleted by a concurrent reindex does not fail the query."""
    hits = [*_hits(3), RerankedCandidate(chunk_id="gone", text="", score=0.5,
                                         rank=2, retrieval_rank=2)]
    assert len(assemble_context(conn, hits, _config(1000))) == 1
