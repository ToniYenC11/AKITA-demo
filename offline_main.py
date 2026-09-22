import logging
from pathlib import Path

from fastembed import TextEmbedding

from akita.ingest.index import chunk_md, embed_chunk, load_data

DATA_ROOT = Path("data")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


embedding_model = TextEmbedding(
    model_name="BAAI/bge-small-en-v1.5"
) # Replace with own embedding model

def main():
    logger.info("Starting ingestion")
    logger.info("Data directory: %s", DATA_ROOT)

    # extract
    try:
        documents = load_data(DATA_ROOT) #TODO: Add before this a line to extract infromation from PDFs 
    except Exception:
        logger.exception("Failed to load documents")
        raise
    
    logger.info("Loaded %d documents", len(documents))

    total_chunks = 0

    for document in documents:
        source = document["source"]
        logger.info("Processing: %s", source)

        try:
            chunks = chunk_md(document["text"])

            logger.info(
                "Created %d chunks from %s",
                len(chunks),
                source,
            )

            embeddings = embed_chunk(chunks, embedding_model)

            logger.info(
                "Created %d embeddings from %s",
                len(embeddings),
                source,
            )

            if len(chunks) != len(embeddings):
                raise RuntimeError(
                    f"Chunk/embedding count mismatch for {source}: "
                    f"{len(chunks)} chunks, {len(embeddings)} embeddings"
                )

            document["chunks"] = chunks
            document["embeddings"] = embeddings

            total_chunks += len(chunks)

            logger.info("Finished: %s", source)

        except Exception:
            logger.exception("Failed to process: %s", source)
            raise

    logger.info(
        "Ingestion complete: %d documents, %d chunks",
        len(documents),
        total_chunks,
    )

    return documents

if __name__ == "__main__":
    main()
