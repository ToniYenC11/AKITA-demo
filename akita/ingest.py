"""
Contains the code for:
- Ingestion of pdf documents
- Chunking logic by hierarchy
- Extract chunking metadata (Date, Title, Headings)
"""

import hashlib
import re
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.settings import settings as docling_settings
from langchain_docling import DoclingLoader
from langchain_docling.loader import ExportType

from akita.exceptions import IngestError

docling_settings.perf.page_batch_size = 1

options = PdfPipelineOptions()

options.do_ocr = False
options.layout_batch_size = 1
options.table_batch_size = 1
options.accelerator_options = AcceleratorOptions(
    num_threads=4,
    device="auto"
)
options.do_formula_enrichment = True

converter = DocumentConverter(
    format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
)

def load_doc(pdf_path: str|Path):
    # First index: document count. Second index: Page number
    """
    Loads the document for processing
    
    Args:
        pdf_path (str | Path): Path to the PDF file
        device (str): torch.device or 'cpu' 
    Returns:
        None
    """
    
    pdf_path = str(pdf_path) # just in case of Path class
    
    if not pdf_path.endswith(".pdf"):
        raise IngestError("NOT_PDF", "The file is not a PDF.")
    try:
        pdf_loader = DoclingLoader(file_path=pdf_path,converter=converter) # Output is chunks, not markdown
        documents = pdf_loader.load()
        return documents
    except Exception as exc:
        raise IngestError("IngestionError", f"There is an error loading {pdf_path}. Ensure the file is not corrupted and try again.") from exc
    
# Chuking
# TODO: Use context-aware chunking instead of pattern-aware chunking

#Regex to scrape 
HEADING = re.compile(
    r"^\d+(\.\d+)*\.?\s+[A-Z][^.]{2,80}$"
    r"|^(Abstract|Introduction|Background|Related Work|Methods?|Methodology"
    r"|Experiments?|Results|Discussion|Conclusions?|Limitations)\s*$",
    re.IGNORECASE,
)
REFS = re.compile(r"^(\d+\.?\s+|[IVX]+\.?\s+)?(references|bibliography)$", re.IGNORECASE)
EMAIL = re.compile(r"\S+@\S+\.\w+")
NAME = r"[A-Z][A-Za-z'’-]+"
ET_AL = re.compile(rf"{NAME}(?: and {NAME})? et al\.(?:\s*\(\d{{4}}\)|,\s*\d{{4}})?")
AND_YEAR = re.compile(rf"{NAME} and {NAME} \(\d{{4}}\)")
IEEE_CIT = re.compile(r'(?:\[\d+\]\s*)+')

def scrub_authors(text:str):
    """
    Remove author names, the et.al, and the pattern (Name and Name, year) common on in-text citations in APA format
    """
    text = EMAIL.sub("[email removed]", text)
    text = ET_AL.sub("prior work", text)
    return AND_YEAR.sub("prior work", text)\
        
def pdf_id(data):
    """
    Used to generate a hash value for each document to be used as an id for each document 
    """
    return hashlib.sha256(data).hexdigest()[:12]