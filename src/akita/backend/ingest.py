from langchain_community.document_loaders import PyMuPDFLoader
from pathlib import Path

def load_doc(pdf_path: str|Path):
    pdf_path = str(pdf_path) # just in case of Path class 
    pdf_loader = PyMuPDFLoader(file_path=pdf_path)
    documents = pdf_loader.load()
    return documents