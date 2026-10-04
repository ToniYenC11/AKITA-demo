import hashlib
import re
from pathlib import Path

import pypdfium2 as pdfium

MAX_BYTES = 26_214_400
CHUNK, OVERLAP = 1000, 150

HEADING = re.compile(
    r"^\d+(\.\d+)*\.?\s+[A-Z][^.]{2,80}$"
    r"|^(Abstract|Introduction|Background|Related Work|Methods?|Methodology"
    r"|Experiments?|Results|Discussion|Conclusions?|Limitations)\s*$",
    re.I,
)
REFS = re.compile(r"^(\d+\.?\s+|[IVX]+\.?\s+)?(references|bibliography)$", re.I)
EMAIL = re.compile(r"\S+@\S+\.\w+")
NAME = r"[A-Z][A-Za-z'’-]+"
ET_AL = re.compile(rf"{NAME}(?: and {NAME})? et al\.(?:\s*\(\d{{4}}\)|,\s*\d{{4}})?")
AND_YEAR = re.compile(rf"{NAME} and {NAME} \(\d{{4}}\)")


class IngestError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def scrub_authors(text):
    text = EMAIL.sub("[email removed]", text)
    text = ET_AL.sub("prior work", text)
    return AND_YEAR.sub("prior work", text)


def pdf_id(data):
    return hashlib.sha256(data).hexdigest()[:12]


def open_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise IngestError("NOT_PDF", "The file is not a PDF.")
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise IngestError("NOT_PDF", "The file is not a PDF.") from None


def extract_pages(pdf):
    return [p.get_textpage().get_text_range() for p in pdf]


def get_title(pdf, filename, title=None):
    if title and title.strip():
        return title.strip()
    meta = (pdf.get_metadata_dict().get("Title") or "").strip()
    return meta if len(meta.split()) >= 3 else Path(filename).stem


def clean_pages(pages):
    """Steps 5-7: page text to scrubbed lines per page."""
    out = []
    for i, text in enumerate(pages):
        lines = scrub_authors(text).splitlines()
        if i == 0:
            start = next((n for n, ln in enumerate(lines) if ln.strip().lower().startswith("abstract")), 0)
            lines = lines[start:]
        ref = next((n for n, ln in enumerate(lines) if REFS.match(ln.strip())), None)
        if ref is not None:
            out.append(lines[:ref])
            break
        out.append(lines)
    return out


def chunk_pages(pages):
    """Steps 8-9: lines per page to chunks with section and page."""
    chunks, section = [], None
    for page_no, lines in enumerate(pages, 1):
        text, marks, pos = "\n".join(lines), [], 0
        for ln in lines:
            if HEADING.match(ln.strip()):
                marks.append((pos, ln.strip()))
            pos += len(ln) + 1
        start = 0
        while start < len(text):
            for off, heading in marks:
                if off <= start:
                    section = heading
            piece = text[start : start + CHUNK].strip()
            if piece:
                chunks.append({"text": piece, "section": section, "page": page_no})
            if start + CHUNK >= len(text):
                break
            start += CHUNK - OVERLAP
        if marks:
            section = marks[-1][1]
    return chunks
