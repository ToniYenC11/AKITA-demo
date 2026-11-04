"""
Contains the code for:
- Ingestion of pdf documents
- Chunking logic by hierarchy
- Extract chunking metadata (Date, Title, Headings)
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.settings import settings as docling_settings
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc.document import DoclingDocument

from akita.exceptions import IngestError

logger = logging.getLogger(__name__)

# Docling memory safety: one page in flight at a time. Raise once the corpus
# runs clean and throughput matters more than peak RSS.
PAGE_BATCH_SIZE = 1
LAYOUT_BATCH_SIZE = 1
TABLE_BATCH_SIZE = 1
NUM_THREADS = 4

# OCR is off: the corpus is born-digital. Scanned PDFs will parse successfully
# but yield almost no text — offline_ingest.py warns on low chunk counts.
DO_OCR = False
DO_FORMULA_ENRICHMENT = True

HASH_BLOCK_SIZE = 1 << 20


def build_converter(num_threads: int = NUM_THREADS) -> DocumentConverter:
    """Construct a PDF converter for the corpus.

    Built lazily rather than at import time so that importing this module does
    not load Docling's layout models.

    Args:
        num_threads: Thread count for the accelerator backend.

    Returns:
        A converter configured for born-digital PDFs with formula enrichment.
    """
    docling_settings.perf.page_batch_size = PAGE_BATCH_SIZE

    options = PdfPipelineOptions()
    options.do_ocr = DO_OCR
    options.do_formula_enrichment = DO_FORMULA_ENRICHMENT
    options.layout_batch_size = LAYOUT_BATCH_SIZE
    options.table_batch_size = TABLE_BATCH_SIZE
    options.accelerator_options = AcceleratorOptions(
        num_threads=num_threads,
        device="auto",
    )

    logger.info("Converter built | ocr=%s | threads=%d", DO_OCR, num_threads)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )

def pdf_id(pdf_path: Path, block_size: int = HASH_BLOCK_SIZE) -> str:
    """Compute a stable content ID for a PDF without loading it into memory.

    Args:
        pdf_path: Path to the source PDF.
        block_size: Bytes read per iteration.

    Returns:
        Full SHA-256 hex digest of the file bytes. Identical content under
        different filenames yields the same ID; a re-exported copy of the same
        paper does not.

    Raises:
        IngestError: If the file cannot be read.
    """
    digest = hashlib.sha256()
    try:
        with pdf_path.open("rb") as handle:
            for block in iter(lambda: handle.read(block_size), b""):
                digest.update(block)
    except OSError as exc:
        logger.error("Hash failed | path=%s", pdf_path)
        raise IngestError("HASH_FAILED", f"Cannot read {pdf_path.name}.") from exc

    return digest.hexdigest()

def load_doc(pdf_path: Path, converter: DocumentConverter) -> DoclingDocument:
    """Parse a PDF into a structured document tree.

    Args:
        pdf_path: Path to the source PDF.
        converter: Converter from :func:`build_converter`, reused across calls.

    Returns:
        Parsed document with its section tree and page provenance intact.

    Raises:
        IngestError: If the file is not a PDF or conversion fails.
    """
    if pdf_path.suffix.lower() != ".pdf":
        raise IngestError("NOT_PDF", f"{pdf_path.name} is not a PDF.")

    # PHI CONTACT: none — inputs are published literature PDFs.
    try:
        result = converter.convert(pdf_path)
    except Exception as exc:
        # The cause may be the environment, not the file, so log the trace.
        logger.exception("Conversion failed | path=%s", pdf_path)
        raise IngestError(
            "CONVERSION_FAILED",
            f"Error loading {pdf_path.name}: {type(exc).__name__}: {exc}",
        ) from exc

    logger.debug("Parsed | file=%s", pdf_path.name)
    return result.document