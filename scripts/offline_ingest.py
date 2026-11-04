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

from dotenv import load_dotenv

from akita.config import get_dsn
from akita.corpus import iter_pdfs, source_path_of
from akita.exceptions import IngestError
from akita.ingest import build_converter
from akita.manifest import IngestManifest, index_mismatches, write_index_metadata
from akita.pipeline import ingest_document

logger = logging.getLogger("offline_ingest")
load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"

# Distinct from 1 (some files failed): nothing was attempted.
EXIT_INDEX_MISMATCH = 2


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the ingestion run."""
    parser = argparse.ArgumentParser(description="Index a PDF corpus for retrieval.")
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--dry-run",action="store_true",
                        help="Parse and chunk without embedding, storing, or recording to the manifest.")
    parser.add_argument(
        "--reindex",
        action="store_true",
        help="Re-process documents already present in the manifest.",
    )
    parser.add_argument(
        "--force-prune",
        action="store_true",
        help="Allow pruning more than the safety threshold of the corpus.",
    )
    return parser.parse_args()


def main() -> int:
    """Run one ingestion pass and return a process exit code."""
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, stream=sys.stdout)
    load_dotenv()
    args = parse_args()

    if args.reindex:
        logger.warning("Reindex requested | existing manifest entries ignored")
    if args.dry_run:
        logger.warning("Dry run | nothing will be embedded, stored, or recorded")

    seen: set[str] = set()
    indexed = skipped = failed = total_chunks = 0

    with IngestManifest(get_dsn()) as manifest:
        mismatches = index_mismatches(manifest.connection)
        if mismatches and not args.reindex:
            for problem in mismatches:
                logger.log(
                    logging.WARNING if args.dry_run else logging.CRITICAL,
                    "Index model mismatch | %s", problem,
                )
            if not args.dry_run:
                # New vectors would mix with old ones of the same dimension,
                # which Postgres accepts and search silently gets wrong.
                logger.critical("Refusing to ingest | re-run with --reindex")
                return EXIT_INDEX_MISMATCH

        converter = build_converter()

        for pdf_path in iter_pdfs(args.data_root):
            # Recorded before the try: a file that fails to parse keeps its
            # existing chunks rather than being pruned over a transient error.
            source_path = source_path_of(pdf_path, args.data_root)
            seen.add(source_path)

            try:
                chunk_count = ingest_document(
                    pdf_path,
                    args.data_root,
                    converter,
                    manifest,
                    force=args.reindex,
                    dry_run=args.dry_run,
                )
            except IngestError as exc:
                # One bad PDF must not abort a corpus-wide run.
                failed += 1
                logger.error("Ingest failed | file=%s | %s", source_path, exc)
                continue

            if chunk_count:
                indexed += 1
                total_chunks += chunk_count
            else:
                skipped += 1

        # Guarded by `seen`: an empty or unreadable corpus directory must not
        # be read as "every document was deleted".
        if seen and not args.dry_run:
            try:
                pruned = manifest.prune(seen, force=args.force_prune)
                if pruned:
                    logger.info("Pruned | documents=%d", pruned)
            except RuntimeError as exc:
                # Refusing to prune must not discard the ingest work that
                # already committed, but the run is still a failure.
                failed += 1
                logger.error("Prune refused | %s", exc)

        # Only a clean run proves every stored vector came from this model. A
        # reindex that failed part-way leaves old vectors, so the next run
        # must still demand --reindex.
        if not args.dry_run and not failed:
            write_index_metadata(manifest.connection)
        elif not args.dry_run and mismatches:
            logger.warning("Index metadata not updated | the reindex had failures")

    logger.info(
        "Run complete | dry_run=%s | processed=%d | skipped=%d | failed=%d | chunks=%d",
        args.dry_run, indexed, skipped, failed, total_chunks,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
