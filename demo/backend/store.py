import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .ingest import IngestError, chunk_pages, clean_pages, extract_pages, get_title, open_pdf, pdf_id

_model = None


def _embedder():
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        _model = TextEmbedding("BAAI/bge-small-en-v1.5")
    return _model


def _unit(v):
    v = np.asarray(v, dtype="float32")
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def embed_passages(texts):
    return _unit(np.array(list(_embedder().passage_embed(texts))))


def embed_query(q):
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
        self.docs = self._load("documents.json", [])
        self.chunks = self._load("chunks.json", [])
        vp = self.root / "vectors.npy"
        self.vectors = np.load(vp) if vp.exists() else np.zeros((0, 384), dtype="float32")

    def _load(self, name, default):
        p = self.root / name
        return json.loads(p.read_text()) if p.exists() else default

    def has(self, doc_id):
        return any(d["id"] == doc_id for d in self.docs)

    def add(self, doc, chunks, vectors):
        with self.lock:
            docs = self.docs + [doc]
            all_chunks = self.chunks + [{**c, "doc_id": doc["id"]} for c in chunks]
            new = np.asarray(vectors, dtype="float32")
            all_vectors = np.vstack([self.vectors, new]) if len(self.vectors) else new
            _write(self.root / "vectors.npy", lambda f: np.save(f, all_vectors))
            _write(self.root / "chunks.json", lambda f: f.write(json.dumps(all_chunks).encode()))
            _write(self.root / "documents.json", lambda f: f.write(json.dumps(docs).encode()))
            self.docs, self.chunks, self.vectors = docs, all_chunks, all_vectors

    def retitle(self, by_filename):
        with self.lock:
            for d in self.docs:
                d["title"] = by_filename.get(d["filename"], d["title"])
            _write(self.root / "documents.json", lambda f: f.write(json.dumps(self.docs).encode()))

    def search(self, qvec, k):
        scores = self.vectors @ qvec
        top = np.argsort(-scores)[:k]
        titles = {d["id"]: d["title"] for d in self.docs}
        return [{**self.chunks[i], "title": titles[self.chunks[i]["doc_id"]], "score": float(scores[i])}
                for i in top]

    def add_document(self, data, filename, title=None):
        """Steps 1-11: PDF bytes to a stored document."""
        doc_id = pdf_id(data)
        existing = next((d for d in self.docs if d["id"] == doc_id), None)
        if existing:
            raise IngestError("DUPLICATE", f"This PDF is already in the library as: {existing['title']}")
        pdf = open_pdf(data)
        chunks = chunk_pages(clean_pages(extract_pages(pdf)))
        if not chunks:
            raise IngestError("NO_TEXT", "The PDF has no readable text.")
        doc = {"id": doc_id, "title": get_title(pdf, filename, title), "filename": filename,
               "pages": len(pdf), "chunks": len(chunks),
               "added_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        self.add(doc, chunks, embed_passages([c["text"] for c in chunks]))
        return doc
