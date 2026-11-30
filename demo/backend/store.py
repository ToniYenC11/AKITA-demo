import contextlib
import fcntl
import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np

from .device import PROFILE
from .ingest import (
    IngestError,
    chunk_pages,
    clean_pages,
    extract_pages,
    get_title,
    open_pdf,
    pdf_id,
)

_model = None
BATCH = 16
MAX_PASSAGES = 10  # prompt budget: about 250 tokens each in num_ctx 4096
OLLAMA = "http://127.0.0.1:11434"
PDFS = Path(__file__).resolve().parents[2] / "data" / "pdf"
QUERY_TASK = "Given a question, retrieve passages from research papers that answer it"


def _embedder():
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        # fastembed defaults to /tmp, which a reboot clears
        cache = os.environ.get("FASTEMBED_CACHE_PATH") or Path.home() / ".cache" / "fastembed"
        _model = TextEmbedding(PROFILE["embedder"], cache_dir=str(cache))
    return _model


def _ollama_embed(texts):
    """Embed texts with the Ollama embedder model."""
    model = PROFILE["embedder"]
    try:
        r = httpx.post(f"{OLLAMA}/api/embed", json={"model": model, "input": texts}, timeout=120)
    except httpx.HTTPError:
        raise IngestError("LLM_UNAVAILABLE", f"Ollama does not answer. Run: ollama pull {model}") from None
    if r.status_code != 200:
        raise IngestError("LLM_UNAVAILABLE", f"Ollama cannot use the embedder. Run: ollama pull {model}")
    return r.json()["embeddings"]


def _unit(v):
    v = np.asarray(v, dtype="float32")
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def embed_passages(texts):
    if PROFILE["name"] == "gpu":
        return _unit(_ollama_embed(texts))
    return _unit(np.array(list(_embedder().passage_embed(texts))))


def embed_query(q):
    if PROFILE["name"] == "gpu":  # Qwen3-Embedding wants an instruction on queries only
        return _unit(_ollama_embed([f"Instruct: {QUERY_TASK}\nQuery:{q}"])[0])
    return _unit(next(iter(_embedder().query_embed([q]))))


def _write(path, writer):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        writer(f)
    os.replace(tmp, path)


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self._read()

    def _read(self):
        """Load the library from disk."""
        self.stamp = self._stamp()
        self.docs = self._load("documents.json", [])
        self.chunks = self._load("chunks.json", [])
        vp = self.root / "vectors.npy"
        dim = PROFILE["dim"]
        self.vectors = np.load(vp) if vp.exists() else np.zeros((0, dim), dtype="float32")
        if len(self.vectors) and self.vectors.shape[1] != dim:
            raise RuntimeError(f"{vp} holds {self.vectors.shape[1]}-dim vectors, but {PROFILE['embedder']} "
                               f"makes {dim}. Seed this store again.")

    def _stamp(self):
        p = self.root / "documents.json"
        return p.stat().st_mtime_ns if p.exists() else None

    @contextlib.contextmanager
    def _writing(self):
        """Lock out other threads and processes; reload if another process wrote."""
        with self.lock, open(self.root / ".lock", "a") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)  # e.g. seed and server on one library
            if self._stamp() != self.stamp:
                self._read()
            yield
            self.stamp = self._stamp()

    def refresh(self):
        """Reload if another process changed the library."""
        if self._stamp() != self.stamp:
            with self._writing():
                pass

    def _load(self, name, default):
        p = self.root / name
        return json.loads(p.read_text()) if p.exists() else default

    def has(self, doc_id):
        return any(d["id"] == doc_id for d in self.docs)

    def add(self, doc, chunks, vectors, pdf=None):
        with self._writing():
            if self.has(doc["id"]):
                raise IngestError("DUPLICATE", "This PDF is already in the library.")
            if pdf is not None:  # saved first, so a listed document always has its PDF
                (self.root / "pdfs").mkdir(exist_ok=True)
                _write(self.root / "pdfs" / f"{doc['id']}.pdf", lambda f: f.write(pdf))
            docs = self.docs + [doc]
            all_chunks = self.chunks + [{**c, "doc_id": doc["id"]} for c in chunks]
            new = np.asarray(vectors, dtype="float32")
            all_vectors = np.vstack([self.vectors, new]) if len(self.vectors) else new
            _write(self.root / "vectors.npy", lambda f: np.save(f, all_vectors))
            _write(self.root / "chunks.json", lambda f: f.write(json.dumps(all_chunks).encode()))
            _write(self.root / "documents.json", lambda f: f.write(json.dumps(docs).encode()))
            self.docs, self.chunks, self.vectors = docs, all_chunks, all_vectors

    def retitle(self, by_filename):
        with self._writing():
            for d in self.docs:
                d["title"] = by_filename.get(d["filename"], d["title"])
            _write(self.root / "documents.json", lambda f: f.write(json.dumps(self.docs).encode()))

    def pdf_path(self, doc):
        """Saved PDF, else the seed file with the same bytes."""
        saved = self.root / "pdfs" / f"{doc['id']}.pdf"
        if saved.exists():
            return saved
        seed = PDFS / Path(doc["filename"]).name
        return seed if seed.is_file() and pdf_id(seed.read_bytes()) == doc["id"] else None

    def search(self, qvec, k):
        """Top k documents, each with its passages that rank above the next document."""
        scores = self.vectors @ qvec
        groups = {}
        for i in np.argsort(-scores):
            doc_id = self.chunks[i]["doc_id"]
            if doc_id not in groups:
                if len(groups) == k:
                    break
                groups[doc_id] = []
            groups[doc_id].append(i)
        # every document keeps its best passage; spare budget goes to the next best passages
        extra = sorted((i for g in groups.values() for i in g[1:]), key=lambda i: -scores[i])
        keep = {g[0] for g in groups.values()} | set(extra[: max(MAX_PASSAGES - len(groups), 0)])
        titles = {d["id"]: d["title"] for d in self.docs}
        hits = []
        for doc_id, idx in groups.items():
            passages = [{**self.chunks[i], "score": float(scores[i])} for i in idx if i in keep]
            hits.append({**passages[0], "title": titles[doc_id], "passages": passages})
        return hits

    def ingest_events(self, data, filename, title=None):
        """Steps 1-11 as progress events. Saves only at the end."""
        doc_id = pdf_id(data)
        existing = next((d for d in self.docs if d["id"] == doc_id), None)
        if existing:
            raise IngestError("DUPLICATE", f"This PDF is already in the library as: {existing['title']}")
        pdf = open_pdf(data)
        n = len(pdf)
        yield {"type": "progress", "stage": "reading", "message": f"Reading {n} page{'s' * (n != 1)}"}
        pages = extract_pages(pdf)
        chunks = chunk_pages(clean_pages(pages))
        if not chunks:
            raise IngestError("NO_TEXT", "The PDF has no readable text.")
        yield {"type": "progress", "stage": "splitting", "message": f"Split into {len(chunks)} passages"}
        texts, parts = [c["text"] for c in chunks], []
        for i in range(0, len(texts), BATCH):
            parts.append(embed_passages(texts[i : i + BATCH]))
            yield {"type": "progress", "stage": "embedding", "done": min(i + BATCH, len(texts)), "total": len(texts)}
        yield {"type": "progress", "stage": "saving"}
        doc = {"id": doc_id, "title": get_title(pdf, filename, title, pages), "filename": filename,
               "pages": n, "chunks": len(chunks),
               "added_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
        self.add(doc, chunks, np.vstack(parts), data)
        yield {"type": "done", "document": doc}

    def add_document(self, data, filename, title=None):
        """PDF bytes to a stored document."""
        for event in self.ingest_events(data, filename, title):
            pass
        return event["document"] # pyright: ignore[reportPossiblyUnboundVariable]
