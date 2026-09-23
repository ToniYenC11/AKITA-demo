#Refs: https://docling-project.github.io/docling/_generated/examples/rag_langchain/#setup

#import docling
from docling.document_converter import DocumentConverter
from pathlib import Path
from langchain_docling.loader import ExportType
from langchain_docling import DoclingLoader
from langchain

def extract_pdfs(dir:Path, export_type=EXPORT_TYPE, tokenizer):
    for file in dir.iterdir():
        try:
            # Docling document extraction
            loader = DoclingLoader(
                file_path = file.resolve(),
                export_type=EXPORT_TYPE,
                chuncker=HybridChunker(tokenizer=tokenizer)
            )
        except Exception as e:
            # Input logger
            raise e
