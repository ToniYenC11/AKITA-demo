"""
retrieval.py — Candidate generation from the Akita index.

Two independent retrievers over the same chunks table: dense vector search for
meaning, sparse keyword search for exact terms. Their failure modes are close
to complementary, which is the reason both exist — dense search smooths over
rare tokens and exact figures, sparse search cannot handle paraphrase.

Both are tuned for recall, not precision: a passage missed here cannot be
recovered by any later stage. Narrowing is the reranker's job.

This module does NOT embed, fuse, or rerank.

Usage:
    from akita.retrieval import search_dense, search_sparse

Compliance note:
    This module reads indexed literature only — no PHI.
    Audit trail: not required.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from akita.manifest import check_index_compatible

logger = logging.getLogger(__name__)

# Wider than the final context on purpose: recall at this stage is the ceiling
# on everything downstream.
DEFAULT_LIMIT = 50

# HNSW explores ef_search candidates per query. Higher means better recall at
# higher latency. A value below the limit silently caps results.
HNSW_EF_SEARCH = 100

TEXT_SEARCH_CONFIG = "english"

SOURCE_DENSE = "dense"
SOURCE_SPARSE = "sparse"


@dataclass(frozen=True)
class Candidate:
    """A retrieved chunk with the score from one retriever.

    Attributes:
        chunk_id: Links back to the indexed chunk and its document.
        text: Chunk text, for reranking and display. Never embed_text.
        score: Retriever-native score. Not comparable across retrievers.
        rank: Position in this retriever's list, 1-based. What RRF consumes.
        source: Which retriever produced this, for diagnosing recall gaps.
    """

    chunk_id: str
    text: str
    score: float
    rank: int
    source: str


def prepare_connection(conn: psycopg.Connection) -> None:
    """Make a connection ready for search.

    Registers the pgvector type adapters, and checks that the stored vectors
    came from the current embedding model. Must be called once per connection
    before any search.

    Args:
        conn: Open connection to the index database.

    Raises:
        IndexMismatchError: If the index needs a reindex.
    """
    register_vector(conn)
    check_index_compatible(conn)


def search_dense(
    conn: psycopg.Connection,
    query_vector: list[float],
    limit: int = DEFAULT_LIMIT,
    ef_search: int = HNSW_EF_SEARCH,
) -> list[Candidate]:
    """Retrieve chunks by vector similarity to the query.

    Args:
        conn: Open connection, already passed to :func:`prepare_connection`.
        query_vector: Query embedding from akita.embedding.embed_query.
        limit: Maximum candidates to return.
        ef_search: HNSW search breadth for this query only.

    Returns:
        Candidates ordered by similarity, best first. Score is cosine
        similarity in [-1, 1], distance subtracted from one, so that higher
        is better and the two retrievers agree on direction.
    """
    # A plain list is sent as float8[], which has no <=> operator.
    vector = np.asarray(query_vector, dtype=np.float32)

    # SET cannot take a bind parameter, so set_config() is used. is_local
    # scopes it to this transaction, which must hold the SELECT too: on an
    # autocommit connection each statement is otherwise its own transaction.
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(ef_search),))
        cur.execute(
            "SELECT chunk_id, text, 1 - (embedding <=> %s) AS similarity "
            "FROM chunks "
            "ORDER BY embedding <=> %s "
            "LIMIT %s",
            (vector, vector, limit),
        )
        rows = cur.fetchall()

    logger.debug("Dense search | returned=%d", len(rows))
    return [
        Candidate(
            chunk_id=chunk_id,
            text=text,
            score=float(score),
            rank=position,
            source=SOURCE_DENSE,
        )
        for position, (chunk_id, text, score) in enumerate(rows, start=1)
    ]


def search_sparse(
    conn: psycopg.Connection,
    question: str,
    limit: int = DEFAULT_LIMIT,
) -> list[Candidate]:
    """Retrieve chunks by keyword match against the generated tsvector.

    Uses websearch_to_tsquery, which accepts plain user input — quoted
    phrases, OR, leading minus — and never raises on malformed syntax, unlike
    to_tsquery.

    Args:
        conn: Open connection to the index database.
        question: The user's question, unmodified.
        limit: Maximum candidates to return.

    Returns:
        Candidates ordered by rank score, best first. Empty when the question
        contains no indexable terms.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT chunk_id, text, "
            "       ts_rank_cd(tsv, websearch_to_tsquery(%s, %s)) AS rank_score "
            "FROM chunks "
            "WHERE tsv @@ websearch_to_tsquery(%s, %s) "
            "ORDER BY rank_score DESC "
            "LIMIT %s",
            (
                TEXT_SEARCH_CONFIG, question,
                TEXT_SEARCH_CONFIG, question,
                limit,
            ),
        )
        rows = cur.fetchall()

    logger.debug("Sparse search | returned=%d", len(rows))
    return [
        Candidate(
            chunk_id=chunk_id,
            text=text,
            score=float(score),
            rank=position,
            source=SOURCE_SPARSE,
        )
        for position, (chunk_id, text, score) in enumerate(rows, start=1)
    ]