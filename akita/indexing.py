"""
indexing.py — Embedding and vector-store writes for the Akita RAG index.
CervAI+ | DOST-ASTI Computer Software Division

Owns the write path into the vector index and document store. Upserts are keyed
on chunk_id, which is deterministic, so re-ingesting an unchanged document
overwrites its chunks in place rather than duplicating them.

This module does NOT parse or chunk. Not yet implemented.

Usage:
    from akita.indexing import upsert_chunks

Compliance note:
    This module handles no PHI — inputs are published literature PDFs.
    Audit trail: not required.
"""

from __future__ import annotations

import logging

from akita.chunking import Chunk

logger = logging.getLogger(__name__)


def upsert_chunks(chunks: list[Chunk]) -> int:
    """Embed chunks and write them to the vector index and document store.

    Embeds ``chunk.embed_text`` and stores ``text``, ``heading_path``,
    ``page_no``, ``doc_id`` and ``parent_id`` as payload for citation and
    small-to-big retrieval.

    Args:
        chunks: Chunks for a single document, in document order.

    Returns:
        Number of chunks written.

    Raises:
        NotImplementedError: Until the vector store is selected and wired up.
    """
    raise NotImplementedError(
        f"Vector store not wired up; {len(chunks)} chunks were discarded."
    )