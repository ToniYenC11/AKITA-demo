"""
embedding.py — Embedding model and vector generation for Akita.

Single source of truth for the embedding model. Both the ingest side (which
embeds chunks) and the query side (which embeds questions) import from here,
so the two can never drift onto different models — a drift that would make
every similarity score meaningless rather than merely wrong.

The model is loaded once and cached: it is several hundred megabytes and
reloading it per document would dominate ingest time.

Usage:
    from akita.embedding import embed_chunks, embed_query
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import TYPE_CHECKING

import torch
from sentence_transformers import SentenceTransformer

if TYPE_CHECKING:
    from akita.chunking import Chunk

logger = logging.getLogger(__name__)

# Chunking imports these so chunk sizing matches the model's context window.
EMBEDDING_MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_DIM = 1024
MAX_CHUNK_TOKENS = 512

EMBED_BATCH_SIZE = 32
NORMALIZE = True


@lru_cache(maxsize=1)
def get_model() -> SentenceTransformer:
    """Load the embedding model, cached for the process lifetime.

    Returns:
        The model, on CUDA when available.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    # Half precision halves VRAM; CPUs run float32 faster.
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    logger.info(
        "Loading embedder | model=%s | device=%s | dtype=%s",
        EMBEDDING_MODEL_ID, device, dtype,
    )
    return SentenceTransformer(
        EMBEDDING_MODEL_ID, device=device, model_kwargs={"dtype": dtype}
    )


def embed_texts(
    texts: list[str],
    batch_size: int = EMBED_BATCH_SIZE,
    as_query: bool = False,
) -> list[list[float]]:
    """Embed a list of strings.

    Args:
        texts: Strings to embed.
        batch_size: Texts per forward pass.
        as_query: Use the model's query prompt instead of its document
            prompt. Qwen3-Embedding is asymmetric: questions carry an
            instruction prefix, passages do not.

    Returns:
        One vector per input, in the same order.
    """
    if not texts:
        return []

    model = get_model()
    encode = model.encode_query if as_query else model.encode_document
    vectors = encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=NORMALIZE,
        show_progress_bar=False,
    )
    return vectors.tolist()


def embed_chunks(chunks: list[Chunk]) -> list[list[float]]:
    """Embed chunks for indexing.

    Embeds ``embed_text`` — the heading-prefixed form — not ``text``. The
    heading path carries context that makes an otherwise ambiguous chunk
    retrievable.

    Args:
        chunks: Chunks for a single document.

    Returns:
        One vector per chunk, aligned by index.
    """
    vectors = embed_texts([chunk.embed_text for chunk in chunks])
    logger.debug("Embedded chunks | count=%d", len(vectors))
    return vectors


def embed_query(question: str) -> list[float]:
    """Embed a question for retrieval.

    Uses the same model as :func:`embed_chunks`; a different model would place
    the query in an unrelated coordinate space. The model's query prompt is
    added here, so callers pass the question unmodified.

    Args:
        question: The user's question, unmodified.

    Returns:
        A single vector.
    """
    return embed_texts([question], as_query=True)[0]