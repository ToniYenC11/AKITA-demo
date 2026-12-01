import logging
from pathlib import Path

from fastembed import TextEmbedding
from docling.document_converter import DocumentConverter
from langchain_docling.loader import ExportType
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from transformers import AutoTokenizer

from akita.ingest.index import chunk_md, embed_chunk, load_data
from akita.ingest.extract import extract_pdfs

DATA_ROOT = Path("data/pdf")
SAVE_ROOT = Path("data/md")
HF_TOKEN = None #TODO: Set token via env file or YAML config
EMBED_MODEL_ID = "BAAI/bge-small-en-v1.5"
GEN_MODEL_ID = "hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4"
EXPORT_TYPE = ExportType.DOC_CHUNKS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

tokenizer = HuggingFaceTokenizer(
    tokenizer=AutoTokenizer.from_pretrained(EMBED_MODEL_ID)
)
embedding_model = TextEmbedding(
    model_name=EMBED_MODEL_ID
)

def main():
    logger.info("Starting ingestion")
    logger.info("Data directory: %s", DATA_ROOT)

    try:
        extract_pdfs(DATA_ROOT, EXPORT_TYPE, tokenizer)
        documents = load_data(SAVE_ROOT) #TODO: Add before this a line to extract infromation from PDFs 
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
