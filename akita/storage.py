from __future__ import annotations
import psycopg
from akita.chunking import Chunk
import logging

logger = logging.getLogger(__name__)

def upsert_document(
    conn: psycopg.Connection,
    doc_id: str,
    filename: str,
    chunks: list[Chunk],
    embeddings: list[list[float]],
) -> int:
    """Write a document's manifest row and all its chunks atomically.

    Args:
        conn: Open connection. The transaction is managed here.
        doc_id: Content hash of the source PDF.
        filename: Source filename, for audit.
        chunks: Chunks for this document, in document order.
        embeddings: Vectors for each chunk, aligned by index.

    Returns:
        Number of chunks written.

    Raises:
        ValueError: If chunks and embeddings differ in length.
    """
    if len(chunks) != len(embeddings):
        raise ValueError(
            f"Misaligned inputs | chunks={len(chunks)} | embeddings={len(embeddings)}"
        )

    with conn.transaction():
        conn.execute(
            "DELETE FROM ingested_documents WHERE source_path = %s AND doc_id <> %s",
            (source_path, doc_id),
        )
        conn.execute(
            "INSERT INTO ingested_documents (doc_id, filename, chunk_count) "
            "VALUES (%s, %s, %s) "
            "ON CONFLICT (doc_id) DO UPDATE SET "
            "filename = EXCLUDED.filename, chunk_count = EXCLUDED.chunk_count, "
            "ingested_at = now()",
            (doc_id, filename, len(chunks)),
        )
        conn.execute("DELETE FROM chunks WHERE doc_id = %s", (doc_id,))

        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks "
                "(chunk_id, doc_id, parent_id, text, heading_path, page_no, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "text = EXCLUDED.text, embedding = EXCLUDED.embedding",
                [
                    (c.chunk_id, doc_id, c.parent_id, c.text,
                     list(c.heading_path), c.page_no, e)
                    for c, e in zip(chunks, embeddings)
                ],
            )

    logger.info("Committed | doc_id=%s | chunks=%d", doc_id, len(chunks))
    return len(chunks)
