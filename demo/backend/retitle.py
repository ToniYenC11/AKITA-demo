"""Recompute titles that fail the title check. Dry run unless --apply."""
import argparse
from pathlib import Path

from .ingest import bad_title, extract_pages, get_title, open_pdf
from .device import STORE
from .seed import PDFS
from .store import Store


def plan(store, pdf_dir):
    """(filename, old, new) for each stored title that looks bad."""
    out = []
    for d in store.docs:
        path = Path(pdf_dir) / d["filename"]
        if not bad_title(d["title"], d["filename"]) or not path.exists():
            continue
        pdf = open_pdf(path.read_bytes())
        new = get_title(pdf, d["filename"], None, extract_pages(pdf))
        if new != d["title"]:
            out.append((d["filename"], d["title"], new))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--store", default=STORE)
    ap.add_argument("--pdfs", default=PDFS)
    a = ap.parse_args(argv)
    store = Store(a.store)
    changes = plan(store, a.pdfs)
    for name, old, new in changes:
        print(f"{name}: {old!r} -> {new!r}")
    if a.apply:
        store.retitle({n: new for n, _, new in changes})
    print(f"{len(changes)} title(s) {'updated' if a.apply else 'would change (dry run)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
