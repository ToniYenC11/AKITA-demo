"""
run_eval.py — Retrieval recall harness for the Akita index.

Measures whether the right chunks reach each stage of the funnel. Recall@50 is
the ceiling: a passage missing there can never appear in an answer, so this is
the number to fix before touching reranking or prompting.

Relevant chunks are resolved from expected substrings rather than hand-written
chunk IDs, which would have to be rewritten every time chunking changes.

Usage:
    uv run python evaluation/run_eval.py

Compliance note:
    Reads indexed literature only — no PHI.
    Audit trail: not required.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import psycopg
import yaml
from dotenv import load_dotenv

from akita.config import get_dsn
from akita.embedding import embed_query
from akita.retrieval import prepare_connection, search_dense, search_sparse

logger = logging.getLogger("run_eval")

GOLDEN_PATH = Path(__file__).resolve().parent / "golden.yaml"
RECALL_CUTOFFS = (5, 10, 50)


def resolve_relevant(conn: psycopg.Connection, expect_text: list[str]) -> set[str]:
    """Find the chunk IDs that contain every expected substring.

    Args:
        conn: Open connection to the index database.
        expect_text: Substrings that mark a chunk as relevant, case-insensitive.

    Returns:
        Chunk IDs matching all substrings. Empty means the content is not in
        the index at all — an ingest failure, not a retrieval failure.
    """
    relevant: set[str] | None = None

    for needle in expect_text:
        rows = conn.execute(
            "SELECT chunk_id FROM chunks WHERE text ILIKE %s", (f"%{needle}%",)
        ).fetchall()
        found = {row[0] for row in rows}
        relevant = found if relevant is None else relevant & found

    return relevant or set()


def recall_at(retrieved: list[str], relevant: set[str], k: int) -> float:
    """Fraction of relevant chunks appearing in the first k retrieved."""
    if not relevant:
        return 0.0
    return len(set(retrieved[:k]) & relevant) / len(relevant)


def main() -> int:
    """Run the harness and print per-question and aggregate recall."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    load_dotenv()

    cases = [c for c in yaml.safe_load(GOLDEN_PATH.read_text())
             if c.get("kind") != "unanswerable"]
    totals = {f"dense@{k}": 0.0 for k in RECALL_CUTOFFS}
    totals.update({f"sparse@{k}": 0.0 for k in RECALL_CUTOFFS})
    missing: list[str] = []

    with psycopg.connect(get_dsn()) as conn:
        prepare_connection(conn)

        for case in cases:
            relevant = resolve_relevant(conn, case["expect_text"])

            if not relevant:
                # Nothing in the index matches. This is an ingest problem and
                # must not be averaged in as a retrieval score of zero.
                missing.append(case["id"])
                logger.warning("%s | NO MATCHING CHUNKS IN INDEX", case["id"])
                continue

            dense = [c.chunk_id for c in search_dense(conn, embed_query(case["question"]))]
            sparse = [c.chunk_id for c in search_sparse(conn, case["question"])]

            line = [f"{case['id']} | relevant={len(relevant):2d}"]
            for k in RECALL_CUTOFFS:
                d = recall_at(dense, relevant, k)
                s = recall_at(sparse, relevant, k)
                totals[f"dense@{k}"] += d
                totals[f"sparse@{k}"] += s
                line.append(f"d@{k}={d:.2f} s@{k}={s:.2f}")
            logger.info("  ".join(line))

    scored = len(cases) - len(missing)
    if not scored:
        logger.error("No scorable cases. Check the corpus is indexed.")
        return 1

    logger.info("-" * 60)
    for key, total in totals.items():
        logger.info("mean %-10s %.3f", key, total / scored)
    logger.info("scored=%d | unindexed=%d %s", scored, len(missing), missing or "")

    return 0


if __name__ == "__main__":
    sys.exit(main())