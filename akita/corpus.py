"""
corpus.py — Source file discovery for the Akita RAG corpus.

Walks a corpus directory and yields source documents in deterministic order.
Kept separate from ingestion so that corpus layout rules — which extensions
count, whether subdirectories are included — live in one place.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger(__name__)

PDF_SUFFIX = ".pdf"


def iter_pdfs(data_root: Path) -> Iterator[Path]:
    """Yield PDF paths under the corpus root in deterministic order.

    Sorted so that two runs over an unchanged corpus process documents in the
    same sequence, which keeps logs comparable across runs.

    Args:
        data_root: Directory to search, recursively.

    Yields:
        Paths to PDF files, sorted by full path.

    Raises:
        FileNotFoundError: If ``data_root`` is not an existing directory.
    """
    if not data_root.is_dir():
        logger.critical("Corpus directory not found | path=%s", data_root)
        raise FileNotFoundError(f"No such corpus directory: {data_root}")

    for path in sorted(data_root.rglob("*")):
        if path.is_file() and path.suffix.lower() == PDF_SUFFIX:
            yield path


def source_path_of(pdf_path: Path, data_root: Path) -> str:
    """Path recorded for a PDF: relative, POSIX form."""
    return pdf_path.relative_to(data_root).as_posix()
