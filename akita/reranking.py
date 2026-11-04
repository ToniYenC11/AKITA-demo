"""
reranking.py — Cross-encoder reranking of fused candidates.

The retrievers scored each chunk without seeing the question: embeddings are
computed at index time, and BM25 counts term overlap. A cross-encoder reads
the question and one passage as a single input, so every query token can
attend to every passage token. That joint attention is the source of the
quality gain and the reason it cannot be pre-computed.

Roughly two orders of magnitude slower per item than vector search, which is
why it runs on a fused shortlist rather than the corpus. This is the stage
that converts the funnel's recall into precision.

This module does NOT retrieve, fuse, or assemble context.

Usage:
    from akita.reranking import rerank
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

import torch
from sentence_transformers import CrossEncoder

from akita.fusion import FusedCandidate

logger = logging.getLogger(__name__)

# A cross-encoder, NOT the embedding model. Reranking with a bi-encoder
# reproduces the ranking that retrieved these candidates in the first place.
RERANKER_MODEL_ID = "Qwen/Qwen3-Reranker-0.6B"

RERANK_BATCH_SIZE = 16
MAX_PAIR_LENGTH = 1024
DEFAULT_LIMIT = 5


@dataclass(frozen=True)
class RerankedCandidate:
    """A candidate scored against the question by the cross-encoder.

    Attributes:
        chunk_id: Identifies the chunk.
        text: Chunk text.
        score: Log-odds that the passage is relevant: logit("yes") minus
            logit("no"). 0.0 is even odds, and sigmoid(score) is the
            model's probability of relevance.
        rank: Position after reranking, 1-based.
        retrieval_rank: Position before reranking, for measuring what the
            reranker changed.
    """

    chunk_id: str
    text: str
    score: float
    rank: int
    retrieval_rank: int


@lru_cache(maxsize=1)
def get_reranker() -> CrossEncoder:
    """Load the cross-encoder, cached for the process lifetime.

    Returns:
        The model, on CUDA when available.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    # Half precision halves VRAM; CPUs run float32 faster.
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    logger.info(
        "Loading reranker | model=%s | device=%s | dtype=%s",
        RERANKER_MODEL_ID, device, dtype,
    )
    return CrossEncoder(
        RERANKER_MODEL_ID,
        max_length=MAX_PAIR_LENGTH,
        device=device,
        model_kwargs={"dtype": dtype},
    )


def rerank(
    question: str,
    candidates: list[FusedCandidate],
    limit: int = DEFAULT_LIMIT,
    batch_size: int = RERANK_BATCH_SIZE,
) -> list[RerankedCandidate]:
    """Score candidates against the question and keep the best.

    Scores the bare chunk text, not the heading-prefixed embed_text: the
    cross-encoder reads the passage directly and the heading prefix is
    retrieval scaffolding, not content.

    Args:
        question: The user's question, unmodified.
        candidates: Fused candidates, any order.
        limit: How many to keep.
        batch_size: Pairs per forward pass.

    Returns:
        The top candidates by relevance, best first. Empty input returns empty.
    """
    if not candidates:
        return []

    pairs = [(question, candidate.text) for candidate in candidates]
    scores = get_reranker().predict(pairs, batch_size=batch_size, show_progress_bar=False)

    scored = sorted(
        zip(candidates, scores), key=lambda item: float(item[1]), reverse=True
    )

    reranked = [
        RerankedCandidate(
            chunk_id=candidate.chunk_id,
            text=candidate.text,
            score=float(score),
            rank=position,
            retrieval_rank=candidate.rank,
        )
        for position, (candidate, score) in enumerate(scored[:limit], start=1)
    ]

    moved = sum(1 for c in reranked if c.retrieval_rank > limit)
    logger.debug(
        "Reranked | scored=%d | kept=%d | promoted_from_below_cutoff=%d",
        len(candidates), len(reranked), moved,
    )
    return reranked
