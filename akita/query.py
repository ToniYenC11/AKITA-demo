"""
query.py — Query pipeline orchestration.

Composes the retrieval funnel into one call. Each stage narrows the candidate
set while spending more compute per item: two retrievers sweep the corpus
cheaply, fusion merges them, the cross-encoder judges a shortlist carefully,
and context assembly fits the survivors into the prompt.

All work lives in the stage modules. This file is the sequence and the
parameters, so the whole pipeline is readable without opening six files.

Usage:
    from akita.query import QueryConfig, answer_question
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import psycopg

from akita.context import assemble_context
from akita.embedding import embed_query
from akita.fusion import reciprocal_rank_fusion
from akita.generation import Answer, generate, not_found
from akita.reranking import rerank
from akita.retrieval import search_dense, search_sparse

logger = logging.getLogger(__name__)

# Room in the model's window for the system prompt, the question, the passage
# labels, and the answer, on top of max_context_tokens.
PROMPT_AND_ANSWER_TOKENS = 2048


@dataclass(frozen=True)
class QueryConfig:
    """Tuning parameters for one query.

    Separate from akita.config, which resolves secrets from the environment.
    These are swept by the evaluation harness, so they are passed as values
    rather than read from module globals — one process can then compare
    several settings in a single run.

    Attributes:
        retrieve_k: Candidates per retriever. The recall ceiling for the
            whole pipeline: a passage missed here cannot be recovered.
        fuse_k: Candidates surviving fusion into the reranker. Bounded by
            reranker latency, which is roughly linear in this number.
        context_k: Passages reaching the prompt.
        rrf_k: RRF rank damping constant.
        ef_search: HNSW search breadth per query.
        expand_to_parent: Feed enclosing sections rather than bare chunks.
            Interacts strongly with context_k — ten expanded sections is a
            very different prompt from ten chunks.
        max_context_tokens: Hard cap on assembled context, below the
            generation model's configured window.
        num_ctx: Context window requested from the generation model. Ollama
            reserves memory for all of it when the model loads.
        min_rerank_score: Best rerank score a question needs before the
            model is called. Reranker scores are log-odds, so 0.0 means even
            odds that the best passage is relevant. None disables the check.
    """

    retrieve_k: int = 50
    fuse_k: int = 50
    context_k: int = 5
    rrf_k: int = 60
    ef_search: int = 100
    expand_to_parent: bool = True
    max_context_tokens: int = 8000
    num_ctx: int = 10240
    min_rerank_score: float | None = None

    def __post_init__(self) -> None:
        """Reject a context budget the window cannot hold."""
        needed = self.max_context_tokens + PROMPT_AND_ANSWER_TOKENS
        if needed > self.num_ctx:
            raise ValueError(
                f"num_ctx={self.num_ctx} cannot hold max_context_tokens="
                f"{self.max_context_tokens} plus {PROMPT_AND_ANSWER_TOKENS} "
                "for the prompt and the answer."
            )


def answer_question(
    conn: psycopg.Connection,
    question: str,
    config: QueryConfig | None = None,
) -> Answer:
    """Answer a question against the indexed corpus.

    Args:
        conn: Open connection, already passed to retrieval.prepare_connection.
        question: The user's question, unmodified.
        config: Tuning parameters. Defaults are used when omitted.

    Returns:
        The generated answer with the passages it was grounded in.
    """
    config = config or QueryConfig()

    dense = search_dense(
        conn, embed_query(question), limit=config.retrieve_k, ef_search=config.ef_search
    )
    sparse = search_sparse(conn, question, limit=config.retrieve_k)

    fused = reciprocal_rank_fusion([dense, sparse], limit=config.fuse_k, k=config.rrf_k)
    reranked = rerank(question, fused, limit=config.context_k)

    best = reranked[0].score if reranked else None
    if best is None or (
        config.min_rerank_score is not None and best < config.min_rerank_score
    ):
        # Weak passages invite an answer assembled from unrelated text.
        logger.info("No relevant passage | best_score=%s | model not called", best)
        return not_found(question)

    contexts = assemble_context(conn, reranked, config)

    logger.info(
        "Query served | dense=%d | sparse=%d | fused=%d | contexts=%d | best_score=%.2f",
        len(dense), len(sparse), len(fused), len(contexts), best,
    )
    return generate(question, contexts, num_ctx=config.num_ctx)
