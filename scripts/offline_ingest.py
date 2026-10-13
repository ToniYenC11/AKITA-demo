"""
offline_ingest.py — Offline indexing entrypoint for the Akita RAG corpus.

Drives a full indexing pass: walk the corpus, process each document, report
totals. Documents are processed one at a time, so peak memory is bounded by
the largest single document rather than the corpus size.

All real work lives in the akita package. This script is argument parsing,
the loop, and the exit code.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from akita.corpus import iter_pdfs
from akita.exceptions import IngestError
from akita.ingest import build_converter
from akita.manifest import IngestManifest
from akita.pipeline import ingest_document

logger = logging.getLogger("offline_ingest")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"
DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "data" / "ingest_manifest.sqlite"

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the ingestion run."""
    parser = argparse.ArgumentParser(description="Index a PDF corpus for retrieval.")
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--dry-run",action="store_true",
                        help="Parse and chunk without embedding, storing, or recording to the manifest.")
    parser.add_argument(
        "--reindex",
        action="store_true",
        help="Re-process documents already present in the manifest.",
    )
    return parser.parse_args()


def main() -> int:
    """Run one ingestion pass and return a process exit code."""
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, stream=sys.stdout)
    args = parse_args()

    if args.reindex:
        logger.warning("Reindex requested | existing manifest entries ignored")
    if args.dry_run:
        logger.warning("Dry run | nothing will be embedded, stored, or recorded")

    converter = build_converter()
    indexed = skipped = failed = total_chunks = 0

    with IngestManifest(args.manifest) as manifest:
        for pdf_path in iter_pdfs(args.data_root):
            try:
                chunk_count = ingest_document(
                    pdf_path, converter, manifest, force=args.reindex, dry_run=args.dry_run
                )
            except IngestError as exc:
                # One bad PDF must not abort a corpus-wide run.
                failed += 1
                logger.error("Ingest failed | file=%s | %s", pdf_path.name, exc)
                continue

            if chunk_count:
                indexed += 1
                total_chunks += chunk_count
            else:
                skipped += 1

    logger.info(
        "Run complete | indexed=%d | skipped=%d | failed=%d | chunks=%d",
        indexed, skipped, failed, total_chunks,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())