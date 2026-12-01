import hashlib
import re
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

MAX_BYTES = 104_857_600  # 100 MB; theses with photos reach about 60 MB
NOT_PDF = "The file is not a PDF, or it is damaged. Export the PDF again and upload the new file."
CHUNK, OVERLAP = 1000, 150

HEADING = re.compile(
    r"^\d+(\.\d+)*\.?\s+[A-Z][^.]{2,80}$"
    r"|^(Abstract|Introduction|Background|Related Work|Methods?|Methodology"
    r"|Experiments?|Results|Discussion|Conclusions?|Limitations)\s*$",
    re.IGNORECASE,
)
# singular only in capitals: "Reference" is also a table column header
REFS = re.compile(r"^(\d+\.?\s+|[IVXivx]+\.?\s+)?((?i:references|bibliography)|REFERENCE)$")
TOC_ENTRY = re.compile(r"(^|\s|\.)\d{1,3}$")  # line that ends in a page number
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
        raise IngestError("NOT_PDF", NOT_PDF)
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise IngestError("NOT_PDF", NOT_PDF) from None

def extract_pages(pdf):
    return [p.get_textpage().get_text_range() for p in pdf]


# One place for every "not a real title" rule.
BAD_TITLE = re.compile(
    r"arxiv:|\bdoi\b|http|www\.|\.pdf|\.doc|\.tex\b|microsoft word|untitled|latex"
    r"|ieee transactions|accepted version|author copy|preprint|proceedings of"
    r"|\[[a-z-]+\.[a-z-]+\]|university|department|institute|student member|senior member|fellow|@",
    re.IGNORECASE,
)
PERSON = re.compile(r"^(?:[A-Z][A-Za-z'’.-]*\s?){2,4}$")

def bad_title(text, filename=""):
    words = text.split()
    letters = sum(c.isalpha() for c in text)
    stem = re.sub(r"[\s_-]+", " ", Path(filename).stem).strip().casefold() if filename else None
    sep = r",|;|&|\band\b" if re.search(r"[,;]", text) else r",|;"  # "and" splits names only in a list
    names = [p.strip() for p in re.split(sep, text) if p.strip()]
    return (
        not 3 <= len(words) <= 30
        or bool(BAD_TITLE.search(text))
        or letters < 0.6 * len(text.replace(" ", ""))
        or " ".join(words).casefold() == stem
        or (len(names) >= 2 and all(PERSON.match(n) for n in names))
    )


def big_font_title(pdf):
    """Largest-font text block in the top half of page 1, else None."""
    try:
        page = pdf[0]
        tp = page.get_textpage()
        half = page.get_size()[1] / 2
        lines, text, size = [], "", 0  # (size, text) per upright top-half line
        for i in range(tp.count_chars() + 1):
            ch = tp.get_text_range(i, 1) if i < tp.count_chars() else "\n"
            upright = i < tp.count_chars() and pdfium_raw.FPDFText_GetCharAngle(tp, i) == 0
            if ch in "\r\n" or not upright or tp.get_charbox(i)[3] < half:
                if text.strip():
                    lines.append((size, text))
                text, size = "", 0
                continue
            text += ch
            size = max(size, pdfium_raw.FPDFText_GetFontSize(tp, i))
    except Exception:  # unreadable page or font data: use the next rule
        return None
    blocks = []  # consecutive lines of about the same size
    for sz, t in lines:
        if blocks and abs(blocks[-1][0] - sz) <= 1:
            blocks[-1] = (max(blocks[-1][0], sz), blocks[-1][1] + " " + t)
        else:
            blocks.append((sz, t))
    for _, t in sorted(blocks, key=lambda b: -b[0]):
        t = re.sub(r"\s+", " ", t).strip()
        if not bad_title(t):
            return t
    return None


def get_title(pdf, filename, title=None, pages=()):
    if title and title.strip():
        return title.strip()
    meta = re.sub(r"\s+", " ", pdf.get_metadata_dict().get("Title") or "").strip()
    if meta and not bad_title(meta, filename):
        return meta
    big = big_font_title(pdf)
    if big and not bad_title(big, filename):
        return big
    first = pages[0].splitlines() if pages else []
    line = next((s for s in (re.sub(r"\s+", " ", ln).strip() for ln in first[:10]) if not bad_title(s, filename)), None)
    return line or Path(filename).stem


def toc_page(lines):
    """True when most lines end in a page number."""
    lines = [ln.strip() for ln in lines if ln.strip()]
    return len(lines) >= 5 and sum(bool(TOC_ENTRY.search(ln)) for ln in lines) > len(lines) / 2


def clean_pages(pages):
    """Steps 5-7: page text to scrubbed lines per page."""
    out = []
    for i, text in enumerate(pages):
        lines = scrub_authors(text).splitlines()
        if i == 0:
            start = next((n for n, ln in enumerate(lines) if ln.strip().lower().startswith("abstract")), 0)
            lines = lines[start:]
        ref = next((n for n, ln in enumerate(lines) if REFS.match(ln.strip())), None)
        if ref is not None and not toc_page(lines):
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
