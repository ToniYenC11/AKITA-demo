#Refs: https://docling-project.github.io/docling/_generated/examples/rag_langchain/#setup

#import docling
from docling.document_converter import DocumentConverter
from pathlib import Path
from langchain_docling.loader import ExportType

def extract_pdfs(dir:Path):
    
    for file in dir.iterdir():
        try:
            print("Input logic to extract information")
        except Exception as e:
            # Input logger
            raise e

    return None
