"""
pipeline.py — Per-document ingestion pipeline for the Akita RAG corpus.

Composes hashing, parsing, chunking, indexing, and manifest recording into a
single document-level unit of work. The document row and its chunks are
written in one transaction, so a crash mid-document leaves nothing recorded
and the document is retried on the next run.
"""

from __future__ import annotations

import logging
from pathlib import Path

from docling.document_converter import DocumentConverter

from akita.chunking import build_chunks
from akita.corpus import source_path_of
from akita.embedding import embed_chunks
from akita.ingest import load_doc, pdf_id
from akita.manifest import IngestManifest
from akita.storage import upsert_document

logger = logging.getLogger(__name__)

# OCR is disabled upstream, so an image-only PDF parses successfully but yields
# almost nothing. Below this count, warn rather than indexing an empty document.
MIN_CHUNKS_PER_DOC = 3
DRY_RUN_PREVIEW_COUNT = 3

def ingest_document(
    pdf_path: Path,
    data_root: Path,
    converter: DocumentConverter,
    manifest: IngestManifest,
    force: bool = False,
    dry_run: bool = False,
) -> int:
    """Parse, chunk, embed, and index a single PDF.

    Args:
        pdf_path: Absolute path to the source PDF.
        data_root: Corpus root. The recorded source path is relative to it,
            computed by :func:`akita.corpus.source_path_of` so that it
            matches the set the caller passes to prune.
        converter: Converter reused across documents.
        manifest: Open manifest, whose connection carries the write transaction.
        force: Re-process the document even if the manifest has it.
        dry_run: Parse and chunk only. Nothing is embedded, stored, or recorded.

    Returns:
        Number of chunks written, or the chunk count on a dry run, or 0 if the
        document was skipped.

    Raises:
        IngestError: If hashing or conversion fails.
    """
    source_path = source_path_of(pdf_path, data_root)
    doc_id = pdf_id(pdf_path)
    stored = manifest.stored_path(doc_id)

    if stored is not None and not force:
        # A renamed file keeps its content hash. Follow the move only when the
        # old path is gone: two files with the same content would otherwise
        # take the record from each other on every run.
        if stored != source_path and not dry_run and not (data_root / stored).is_file():
            manifest.relocate(doc_id, source_path)
            logger.info("Relocated | from=%s | to=%s | doc_id=%s", stored, source_path, doc_id)
        logger.info("Skipped, already indexed | file=%s | doc_id=%s", source_path, doc_id)
        return 0

    document = load_doc(pdf_path, converter)
    chunks = list(build_chunks(document, doc_id))

    # OCR is disabled, so an image-only PDF parses successfully but yields
    # almost nothing. Warn rather than silently indexing an empty document.
    if len(chunks) < MIN_CHUNKS_PER_DOC:
        logger.warning(
            "Suspiciously few chunks, possible scanned PDF | file=%s | chunks=%d",
            source_path,
            len(chunks),
        )

    if dry_run:
        for chunk in chunks[:DRY_RUN_PREVIEW_COUNT]:
            logger.info(
                "Chunk preview | id=%s | page=%s | chars=%d | section=%s",
                chunk.chunk_id,
                chunk.page_no,
                len(chunk.text),
                " > ".join(chunk.heading_path) or "(no heading)",
            )
        logger.info(
            "Dry run, nothing embedded or stored | file=%s | chunks=%d",
            source_path,
            len(chunks),
        )
        return len(chunks)

    embeddings = embed_chunks(chunks)
    written = upsert_document(
        manifest.connection, doc_id, source_path, chunks, embeddings
    )

    logger.info("Indexed | file=%s | doc_id=%s | chunks=%d", source_path, doc_id, written)
    return written
