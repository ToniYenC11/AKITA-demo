"""
context.py — Assembling retrieved passages into prompt context.

Takes the reranked shortlist and produces the text the model will read. Three
things happen here that the earlier stages deliberately avoid.

Parent expansion: a chunk is sized for retrieval, not for reading. The chunk
that matched may be a fragment of an argument whose conclusion sits in the
next chunk. Expanding to the enclosing section gives the model the whole
passage while retrieval still operates on the precise fragment.

Deduplication: two reranked chunks often share a section, which would
otherwise be sent twice.

Ordering: attention degrades toward the middle of a long context, so the
best passages go at the edges rather than in reading order.

Usage:
    from akita.context import assemble_context
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

import psycopg

from akita.reranking import RerankedCandidate

if TYPE_CHECKING:
    from akita.query import QueryConfig

logger = logging.getLogger(__name__)

# Rough chars-per-token for English prose. Deliberately conservative: an
# overestimate costs a passage, an underestimate costs silent truncation by
# the generation model.
CHARS_PER_TOKEN = 3.5


@dataclass(frozen=True)
class RetrievedContext:
    """A passage selected for the prompt.

    Attributes:
        chunk_id: The chunk that matched, for tracing a citation back to
            retrieval even when the text shown is the expanded section.
        text: What the model reads — the section when expanded, else the chunk.
        doc_id: Source document hash.
        source_path: Source file, relative to the corpus root.
        heading_path: Section headings from document root to this passage.
        page_no: First page, for citation display.
        rerank_score: Cross-encoder relevance score.
        expanded: Whether text is the enclosing section or the bare chunk.
    """

    chunk_id: str
    text: str
    doc_id: str
    source_path: str
    heading_path: tuple[str, ...]
    page_no: int | None
    rerank_score: float
    expanded: bool


def _estimate_tokens(text: str) -> int:
    """Approximate the token count of a string."""
    return int(len(text) / CHARS_PER_TOKEN)


def _fetch_passages(
    conn: psycopg.Connection,
    chunk_ids: list[str],
    expand: bool,
) -> dict[str, dict]:
    """Load passage text and metadata for the given chunks.

    When expanding, section_text is every chunk sharing the parent section,
    concatenated in document order. chunk_text is always the chunk alone, as
    a fallback for a section too large for the budget.

    Args:
        conn: Open connection to the index database.
        chunk_ids: Chunks to load.
        expand: Also load the enclosing section.

    Returns:
        Mapping of chunk_id to its passage fields.
    """
    if not chunk_ids:
        return {}

    if not expand:
        rows = conn.execute(
            "SELECT c.chunk_id, NULL, c.doc_id, d.source_path, "
            "       c.heading_path, c.page_no, c.parent_id, c.text "
            "FROM chunks c JOIN ingested_documents d USING (doc_id) "
            "WHERE c.chunk_id = ANY(%s)",
            (chunk_ids,),
        ).fetchall()
    else:
        # string_agg over the parent section, ordered by chunk_id — which is
        # doc_id:index, so lexical order is document order.
        rows = conn.execute(
            "SELECT target.chunk_id, "
            "       string_agg(sibling.text, E'\\n\\n' ORDER BY sibling.chunk_id), "
            "       target.doc_id, d.source_path, target.heading_path, "
            "       min(sibling.page_no), target.parent_id, target.text "
            "FROM chunks target "
            "JOIN chunks sibling ON sibling.parent_id = target.parent_id "
            "JOIN ingested_documents d ON d.doc_id = target.doc_id "
            "WHERE target.chunk_id = ANY(%s) "
            "GROUP BY target.chunk_id, target.doc_id, d.source_path, "
            "         target.heading_path, target.parent_id, target.text",
            (chunk_ids,),
        ).fetchall()

    return {
        row[0]: {
            "section_text": row[1],
            "doc_id": row[2],
            "source_path": row[3],
            "heading_path": tuple(row[4]),
            "page_no": row[5],
            "parent_id": row[6],
            "chunk_text": row[7],
        }
        for row in rows
    }


def assemble_context(
    conn: psycopg.Connection,
    reranked: list[RerankedCandidate],
    config: QueryConfig,
) -> list[RetrievedContext]:
    """Turn reranked candidates into the passages the model will read.

    Args:
        conn: Open connection to the index database.
        reranked: Candidates in rerank order, best first.
        config: Supplies expand_to_parent and max_context_tokens.

    Returns:
        Passages in prompt order: best first, second-best last, the remainder
        between. Empty input returns empty.
    """
    if not reranked:
        return []

    passages = _fetch_passages(
        conn, [c.chunk_id for c in reranked], config.expand_to_parent
    )

    selected: list[RetrievedContext] = []
    seen_parents: set[str] = set()
    budget = config.max_context_tokens

    for candidate in reranked:
        passage = passages.get(candidate.chunk_id)
        if passage is None:
            # Indexed when retrieved, gone now — a concurrent re-ingest.
            logger.warning("Chunk vanished between stages | id=%s", candidate.chunk_id)
            continue

        # Siblings of an already-selected section add nothing.
        if passage["parent_id"] in seen_parents:
            continue

        text, expanded = _fit(passage, budget)
        if text is None:
            # Skip rather than stop: a later, smaller passage may still fit.
            logger.debug(
                "Passage over budget, skipped | id=%s | remaining=%d",
                candidate.chunk_id, budget,
            )
            continue

        budget -= _estimate_tokens(text)
        if expanded:
            seen_parents.add(passage["parent_id"])
        selected.append(
            RetrievedContext(
                chunk_id=candidate.chunk_id,
                text=text,
                doc_id=passage["doc_id"],
                source_path=passage["source_path"],
                heading_path=passage["heading_path"],
                page_no=passage["page_no"],
                rerank_score=candidate.score,
                expanded=expanded,
            )
        )

    ordered = _order_for_attention(selected)
    logger.debug(
        "Context assembled | passages=%d | tokens_used=%d",
        len(ordered), config.max_context_tokens - budget,
    )
    return ordered


def _fit(passage: dict, budget: int) -> tuple[str | None, bool]:
    """Pick the largest passage text within budget.

    Prefers the enclosing section. A section larger than the budget falls
    back to the matched chunk, so a long section never costs the hit itself.

    Args:
        passage: Fields from :func:`_fetch_passages`.
        budget: Tokens still available.

    Returns:
        The text and whether it is the section, or (None, False) when even
        the chunk does not fit.
    """
    section = passage["section_text"]
    if section is not None and _estimate_tokens(section) <= budget:
        return section, True
    if _estimate_tokens(passage["chunk_text"]) <= budget:
        return passage["chunk_text"], False
    return None, False


def _order_for_attention(contexts: list[RetrievedContext]) -> list[RetrievedContext]:
    """Place the strongest passages at the start and end of the context.

    Models attend less reliably to the middle of a long context, so the
    best-ranked passage leads, the second-best closes, and the rest fill the
    interior in descending order.

    Args:
        contexts: Passages in rerank order, best first.

    Returns:
        The same passages, reordered.
    """
    if len(contexts) < 3:
        return contexts

    return [contexts[0], *contexts[2:], contexts[1]]
