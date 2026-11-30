import re
from pathlib import Path
import xml.etree.ElementTree as ET

import httpx

from .ingest import IngestError, pdf_id
from .device import STORE
from .store import PDFS, Store

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_ID = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$")


def arxiv_titles(stems):
    """One arXiv request; reads entry id and title only, never authors."""
    r = httpx.get("https://export.arxiv.org/api/query",
                  params={"id_list": ",".join(stems), "max_results": len(stems)}, timeout=60)
    r.raise_for_status()
    out = {}
    for e in ET.fromstring(r.text).iter(f"{ATOM}entry"):
        stem = e.findtext(f"{ATOM}id", "").rsplit("/", 1)[-1]
        out[stem] = re.sub(r"\s+", " ", e.findtext(f"{ATOM}title", "")).strip()
    return out

def pdf_files(folder):
    """Every PDF in folder, any extension case."""
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() == ".pdf")


def main():
    paths = pdf_files(PDFS)
    ids = [p.stem for p in paths if ARXIV_ID.match(p.stem)]  # one bad id fails the whole arXiv request
    try:
        titles = arxiv_titles(ids) if ids else {}
    except Exception as e:
        print(f"WARNING: arXiv titles failed ({type(e).__name__}); using titles from the PDFs.")
        titles = {}
    store, skipped, present = Store(STORE), [], []
    for n, p in enumerate(paths, 1):
        data = p.read_bytes()
        try:
            if store.has(pdf_id(data)):
                present.append(p.name)  # earlier run, or a copy of another file
                continue
            store.add_document(data, p.name, titles.get(p.stem))
            print(f"[{n}/{len(paths)}] added {p.name}", flush=True)
        except IngestError as e:
            skipped.append(f"{p.name}: {e.code} {e.message}")
        except Exception as e:  # keep going; report at the end
            skipped.append(f"{p.name}: FAILED {type(e).__name__}: {e}")
    store.retitle({p.name: titles[p.stem] for p in paths if p.stem in titles})
    print(f"{len(paths)} PDF files: {len(paths) - len(present) - len(skipped)} added, "
          f"{len(present)} already in the library, {len(skipped)} skipped")
    print(f"Library: {len(store.docs)} documents, {len(store.chunks)} chunks")
    for s in skipped:
        print("skipped", s)


if __name__ == "__main__":
    main()
