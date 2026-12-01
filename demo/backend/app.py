import json
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import answer
from .device import PROFILE, STORE
from .ingest import MAX_BYTES, IngestError
from .store import Store, embed_query

OLLAMA = answer.OLLAMA
ROOT = Path(__file__).resolve().parent.parent
store = Store(STORE)
# Ollama must hold the LLM, and on GPU the embedder too.
NEEDED = {answer.MODEL} | ({PROFILE["embedder"]} if PROFILE["name"] == "gpu" else set())
app = FastAPI()

STATUS = {"NOT_PDF": 400, "DUPLICATE": 409, "NO_TEXT": 422, "LLM_UNAVAILABLE": 503, "LLM_TIMEOUT": 504}


def fail(status, code, message):
    return HTTPException(status, {"code": code, "message": message})


@app.get("/api/health")
def health():
    store.refresh()
    try:
        tags = httpx.get(f"{OLLAMA}/api/tags", timeout=2).json()
        ready = NEEDED <= {m.get("name") for m in tags.get("models", [])}
    except Exception:
        ready = False
    return {"status": "ok", "documents": len(store.docs), "chunks": len(store.chunks),
            "llm": answer.MODEL, "llm_ready": ready, "device": PROFILE["name"], "embedder": PROFILE["embedder"]}


@app.get("/api/documents")
def documents():
    store.refresh()
    return {"documents": store.docs[::-1]}


@app.get("/api/documents/{doc_id}/pdf")
def document_pdf(doc_id: str):
    doc = next((d for d in store.docs if d["id"] == doc_id), None)
    path = doc and store.pdf_path(doc)
    if not path:
        raise fail(404, "PDF_NOT_FOUND", "The PDF of this document is not available.")
    return FileResponse(path, media_type="application/pdf", filename=doc["filename"],
                        content_disposition_type="inline")


@app.post("/api/documents", status_code=201)
async def upload(request: Request, filename: str = "", title: str | None = None):
    if not filename.strip():
        raise fail(400, "MISSING_FILENAME", "The filename query parameter is required.")
    data = await request.body()
    if len(data) > MAX_BYTES:
        raise fail(413, "TOO_LARGE", "The file is larger than 100 MB.")
    try:
        return await run_in_threadpool(store.add_document, data, filename.strip(), title)
    except IngestError as e:
        raise fail(STATUS[e.code], e.code, e.message) from None


@app.post("/api/documents/stream")
async def upload_stream(request: Request, filename: str = "", title: str | None = None):
    if not filename.strip():
        raise fail(400, "MISSING_FILENAME", "The filename query parameter is required.")
    data = await request.body()
    if len(data) > MAX_BYTES:
        raise fail(413, "TOO_LARGE", "The file is larger than 100 MB.")
    events = store.ingest_events(data, filename.strip(), title)
    try:
        first = await run_in_threadpool(next, events)  # runs the checks that fail before streaming
    except IngestError as e:
        raise fail(STATUS[e.code], e.code, e.message) from None

    def lines():
        try:
            yield json.dumps(first) + "\n"
            for ev in events:
                yield json.dumps(ev) + "\n"
        except IngestError as e:
            yield json.dumps({"type": "error", "code": e.code, "message": e.message}) + "\n"
        except Exception:
            yield json.dumps({"type": "error", "code": "INGEST_FAILED", "message": "The upload failed."}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


class Ask(BaseModel):
    question: str
    k: int = 5


def prepare(body):
    question = body.question.strip()
    if not 1 <= body.k <= 10:
        raise HTTPException(422, [{"loc": ["body", "k"], "msg": "k must be 1 to 10"}])
    if not question:
        raise fail(400, "EMPTY_QUESTION", "The question is empty.")
    if len(question) > 1000:
        raise fail(400, "QUESTION_TOO_LONG", "The question is longer than 1,000 characters.")
    store.refresh()
    if not store.chunks:
        raise fail(409, "EMPTY_LIBRARY", "The library is empty. Upload a PDF first.")
    try:
        qvec = embed_query(question)
    except IngestError as e:
        raise fail(STATUS[e.code], e.code, e.message) from None
    return question, store.search(qvec, body.k)


@app.post("/api/ask")
def ask(body: Ask):
    question, hits = prepare(body)
    try:
        return answer.ask(question, hits)
    except answer.LLMError as e:
        raise fail(STATUS[e.code], e.code, e.message) from None


@app.post("/api/ask/stream")
def ask_stream(body: Ask):
    question, hits = prepare(body)
    try:
        events = answer.stream(question, hits)  # fails here if Ollama is down
    except answer.LLMError as e:
        raise fail(STATUS[e.code], e.code, e.message) from None

    def lines():
        try:
            for ev in events:
                yield json.dumps(ev) + "\n"
        except answer.LLMError as e:
            yield json.dumps({"type": "error", "code": e.code, "message": e.message}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


# Mounted last so /api routes win; skipped if the folder is missing.
if (ROOT / "frontend" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True))
