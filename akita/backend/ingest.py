from pathlib import Path

from langchain_community.document_loaders import PyMuPDFLoader

from akita.exceptions import IngestError


def load_doc(pdf_path: str|Path):
    pdf_path = str(pdf_path) # just in case of Path class
    if not pdf_path.endswith(".pdf"):
        raise IngestError("NOT_PDF", "The file is not a PDF.")
    try:
        pdf_loader = PyMuPDFLoader(file_path=pdf_path)
        documents = pdf_loader.load()
        return documents
    except Exception as exc:
        raise IngestError("IngestionError", f"There is an error loading {pdf_path}. Ensure the file is not corrupted and try again.") from exc