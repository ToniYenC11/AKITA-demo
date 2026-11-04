from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass

from docling_core.transforms.chunker.base import BaseChunk
from docling_core.transforms.chunker.doc_chunk import DocChunk, DocMeta
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc.document import DoclingDocument
from transformers import AutoTokenizer

from akita.embedding import EMBEDDING_MODEL_ID, MAX_CHUNK_TOKENS

logger = logging.getLogger(__name__)

# The chunker tokenizer MUST match the embedding model. A chunk longer than the
# embedder's window is truncated at embed time and becomes silently unsearchable.
MERGE_PEERS = True

# Dropped wholesale: high token cost, near-zero answer value.
DROP_SECTIONS = frozenset(
    {"references", "bibliography", "acknowledgements", "acknowledgments"}
)
MIN_CHUNK_CHARS = 120

# Section IDs only need to be unique within one document.
SECTION_HASH_LEN = 12

EMAIL = re.compile(r"\S+@\S+\.\w+")
WHITESPACE = re.compile(r"[ \t]+")
SOFT_HYPHEN = re.compile(r"(\w)-\n(\w)")


@dataclass(frozen=True)
class Chunk:
    """A single retrieval unit with full provenance back to its source page.

    Attributes:
        chunk_id: Deterministic ID, stable across re-ingestion of the same file.
        doc_id: Content hash of the source PDF.
        parent_id: ID of the enclosing section, shared by all sibling chunks.
            Enables small-to-big retrieval: search the chunk, feed the section.
            A chunk with no heading is its own parent.
        text: Cleaned chunk text. Shown in citations, never embedded.
        embed_text: Heading-prefixed text. The only field sent to the embedder.
        heading_path: Ordered section headings from document root to this chunk.
        page_no: First page the chunk appears on, for citation display.
    """

    chunk_id: str
    doc_id: str
    parent_id: str
    text: str
    embed_text: str
    heading_path: tuple[str, ...]
    page_no: int | None


def _short_hash(value: str) -> str:
    """Return a truncated SHA-256 digest of a UTF-8 string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:SECTION_HASH_LEN]


def parent_id_for(doc_id: str, chunk_id: str, heading_path: tuple[str, ...]) -> str:
    """Section ID shared by sibling chunks.

    A chunk with no heading has no section to share, so it is its own parent.
    Otherwise every headingless chunk in a document, such as the front matter,
    would expand into one unrelated block.

    Args:
        doc_id: Content hash of the source PDF.
        chunk_id: ID of this chunk.
        heading_path: Section headings from document root to this chunk.

    Returns:
        The parent ID.
    """
    if not heading_path:
        return chunk_id
    return f"{doc_id}:sec:{_short_hash(' > '.join(heading_path))}"


def _clean(text: str) -> str:
    """Normalise chunk text without removing entity-bearing content.

    Author names and citation markers are deliberately preserved: they become
    graph entities and edges in phase two.

    Args:
        text: Raw chunk text as emitted by the chunker.

    Returns:
        Cleaned text with de-hyphenated line breaks and emails redacted.
    """
    text = SOFT_HYPHEN.sub(r"\1\2", text)
    text = EMAIL.sub("[email redacted]", text)
    return WHITESPACE.sub(" ", text).strip()


def _is_dropped(heading_path: tuple[str, ...]) -> bool:
    """Return True if any heading in the path marks a droppable section."""
    return any(h.strip().lower() in DROP_SECTIONS for h in heading_path)


def _build_chunker() -> HybridChunker:
    """Construct a tokenization-aware chunker bound to the embedding model.

    Returns:
        A chunker whose token budget matches the embedder's context window.

    Raises:
        ValueError: If the tokenizer cannot be loaded.
    """
    try:
        # max_tokens lives on the tokenizer, not the chunker, in docling 2.x.
        tokenizer = HuggingFaceTokenizer(
            tokenizer=AutoTokenizer.from_pretrained(EMBEDDING_MODEL_ID),
            max_tokens=MAX_CHUNK_TOKENS,
        )
    except OSError as exc:
        logger.critical("Tokenizer load failed | model=%s", EMBEDDING_MODEL_ID)
        raise ValueError(f"Cannot load tokenizer for {EMBEDDING_MODEL_ID}") from exc

    return HybridChunker(tokenizer=tokenizer, merge_peers=MERGE_PEERS)


def build_chunks(doc: DoclingDocument, doc_id: str) -> Iterator[Chunk]:
    """Chunk a parsed document into cleaned, hierarchy-aware retrieval units.

    Args:
        doc: Parsed document from :func:`akita.ingest.load_doc`.
        doc_id: Content hash of the source PDF, used as the chunk ID prefix.

    Yields:
        Chunk records in document order. Reference sections and chunks shorter
        than ``MIN_CHUNK_CHARS`` are skipped.

    Raises:
        ValueError: If the tokenizer cannot be loaded.
    """
    chunker = _build_chunker()
    kept = 0

    raw_chunk: BaseChunk
    for index, raw_chunk in enumerate(chunker.chunk(dl_doc=doc)):
        # chunk() is declared as yielding BaseChunk; HybridChunker always emits
        # DocChunk. Narrow explicitly so heading and provenance access type-checks.
        if not isinstance(raw_chunk, DocChunk):
            logger.warning("Unexpected chunk type, skipped | type=%s", type(raw_chunk))
            continue

        meta: DocMeta = raw_chunk.meta
        heading_path = tuple(meta.headings or ())

        if _is_dropped(heading_path):
            continue

        text = _clean(raw_chunk.text)
        if len(text) < MIN_CHUNK_CHARS:
            continue

        pages = [prov.page_no for item in meta.doc_items for prov in item.prov]

        kept += 1
        chunk_id = f"{doc_id}:{index:05d}"
        yield Chunk(
            chunk_id=chunk_id,
            doc_id=doc_id,
            parent_id=parent_id_for(doc_id, chunk_id, heading_path),
            text=text,
            embed_text=_clean(chunker.contextualize(chunk=raw_chunk)),
            heading_path=heading_path,
            page_no=min(pages) if pages else None,
        )

    logger.info("Chunked | doc_id=%s | chunks_kept=%d", doc_id, kept)