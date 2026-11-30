import re
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from .ingest import IngestError, pdf_id
from .device import STORE
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
PDFS = ROOT.parent / "data" / "pdf"
ATOM = "{http://www.w3.org/2005/Atom}"


def arxiv_titles(stems):
    """One arXiv request; reads entry id and title only, never authors."""
    r = httpx.get("https://export.arxiv.org/api/query",
                  params={"id_list": ",".join(stems), "max_results": 100}, timeout=60)
    r.raise_for_status()
    out = {}
    for e in ET.fromstring(r.text).iter(f"{ATOM}entry"):
        stem = e.findtext(f"{ATOM}id", "").rsplit("/", 1)[-1]
        out[stem] = re.sub(r"\s+", " ", e.findtext(f"{ATOM}title", "")).strip()
    return out

def main():
    paths = sorted(PDFS.glob("*.pdf"))
    try:
        titles = arxiv_titles([p.stem for p in paths])
    except Exception as e:
        print(f"WARNING: arXiv titles failed ({type(e).__name__}); using filenames.")
        titles = {}
    store, skipped = Store(STORE), []
    for p in paths:
        try:
            if store.has(pdf_id(p.read_bytes())):
                continue  # resume after an interrupted run
            store.add_document(p.read_bytes(), p.name, titles.get(p.stem))
        except IngestError as e:
            skipped.append(f"{p.name}: {e.code}")
    store.retitle({p.name: titles[p.stem] for p in paths if p.stem in titles})
    print(f"{len(store.docs)} documents, {len(store.chunks)} chunks")
    for s in skipped:
        print("skipped", s)


if __name__ == "__main__":
    main()
