"""
pipeline.py — Per-document ingestion pipeline for the Akita RAG corpus.

Composes hashing, parsing, chunking, indexing, and manifest recording into a
single document-level unit of work. Ordering matters: the manifest is written
last, so a crash mid-document leaves that document unmarked and therefore
retried on the next run.
"""

from __future__ import annotations

import logging
from pathlib import Path

from docling.document_converter import DocumentConverter

from akita.chunking import build_chunks
from akita.ingest import load_doc, pdf_id
from akita.manifest import IngestManifest
from akita.storage import upsert_document
from akita.embedding import embed_chunks

logger = logging.getLogger(__name__)

# OCR is disabled upstream, so an image-only PDF parses successfully but yields
# almost nothing. Below this count, warn rather than indexing an empty document.
MIN_CHUNKS_PER_DOC = 3
DRY_RUN_PREVIEW_COUNT = 3

def ingest_document(
    pdf_path: Path,
    converter: DocumentConverter,
    manifest: IngestManifest,
    force: bool = False,
    dry_run: bool = False,
) -> int:
    """Parse, chunk, and index a single PDF.

    Args:
        pdf_path: Path to the source PDF.
        converter: Converter reused across documents.
        manifest: Open manifest used to skip and record work.
        force: Re-process the document even if the manifest has it.
        dry_run: Parse and chunk only. Nothing is embedded, stored, or recorded, so a dry run never affects what a later real run will process.

    Returns:
        Number of chunks written, or 0 if the document was skipped.

    Raises:
        IngestError: If hashing or conversion fails.
        NotImplementedError: Until the indexing stage exists.
    """
    doc_id = pdf_id(pdf_path)

    if manifest.is_ingested(doc_id) and not force:
        logger.info("Skipped, already indexed | file=%s | doc_id=%s", pdf_path.name, doc_id)
        return 0

    document = load_doc(pdf_path, converter)
    chunks = list(build_chunks(document, doc_id))

    if len(chunks) < MIN_CHUNKS_PER_DOC:
        logger.warning(
            "Suspiciously few chunks, possible scanned PDF | file=%s | chunks=%d",
            pdf_path.name,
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
            "Dry run, nothing written | file=%s | chunks=%d | first_heading=%s",
            pdf_path.name,
            len(chunks),
            " > ".join(chunks[0].heading_path) if chunks else "(none)",
        )
        return len(chunks)

    embeddings = embed_chunks(chunks)
    written = upsert_document(manifest.connection, doc_id, pdf_path.name, chunks, embeddings)

    # Manifest last: chunks must be durable before the document counts as done.
    logger.info("Indexed | file=%s | doc_id=%s | chunks=%d", pdf_path.name, doc_id, written)
    return written