"""
fusion.py — Merging ranked candidate lists.

Reciprocal Rank Fusion combines results from retrievers whose scores are not
comparable. A cosine similarity and a BM25 rank score live on different
scales with different distributions, and normalising them requires
assumptions that do not hold across queries. RRF discards the scores and uses
only positions, which is scale-free by construction.

A chunk found by both retrievers accumulates contributions from each and
rises; a chunk found by only one still places on the strength of its rank.

This module does NOT retrieve or rerank.

Usage:
    from akita.fusion import reciprocal_rank_fusion
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from akita.retrieval import Candidate

logger = logging.getLogger(__name__)

# Dampens the advantage of top positions. At the standard 60, rank 1 and rank 2
# score 1/61 and 1/62 — close enough that agreement between retrievers
# outweighs a narrow lead within either one.
RRF_K = 60

DEFAULT_LIMIT = 50


@dataclass(frozen=True)
class FusedCandidate:
    """A candidate with its combined score across retrievers.

    Attributes:
        chunk_id: Identifies the chunk.
        text: Chunk text, carried through for reranking.
        score: Summed reciprocal rank. Comparable only within one fusion.
        rank: Position in the fused list, 1-based.
        sources: Which retrievers found this, for diagnosing coverage.
    """

    chunk_id: str
    text: str
    score: float
    rank: int
    sources: tuple[str, ...]


def reciprocal_rank_fusion(
    lists: list[list[Candidate]],
    limit: int = DEFAULT_LIMIT,
    k: int = RRF_K,
) -> list[FusedCandidate]:
    """Merge ranked candidate lists into one ordered list.

    Args:
        lists: One ranked list per retriever, each ordered best-first. Empty
            lists are harmless — a retriever that matched nothing simply
            contributes nothing.
        limit: Maximum candidates to return.
        k: Rank damping constant.

    Returns:
        Candidates ordered by fused score, best first.
    """
    scores: dict[str, float] = {}
    texts: dict[str, str] = {}
    sources: dict[str, list[str]] = {}

    for candidates in lists:
        for candidate in candidates:
            scores[candidate.chunk_id] = (
                scores.get(candidate.chunk_id, 0.0) + 1.0 / (k + candidate.rank)
            )
            texts.setdefault(candidate.chunk_id, candidate.text)
            sources.setdefault(candidate.chunk_id, []).append(candidate.source)

    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)

    fused = [
        FusedCandidate(
            chunk_id=chunk_id,
            text=texts[chunk_id],
            score=score,
            rank=position,
            sources=tuple(sources[chunk_id]),
        )
        for position, (chunk_id, score) in enumerate(ordered[:limit], start=1)
    ]

    both = sum(1 for c in fused if len(c.sources) > 1)
    logger.debug(
        "Fused | inputs=%d | unique=%d | returned=%d | found_by_both=%d",
        len(lists), len(scores), len(fused), both,
    )
    return fused
