import json
import re
from itertools import chain

import httpx

from .device import PROFILE
from .ingest import scrub_authors

OLLAMA = "http://127.0.0.1:11434"
MODEL = PROFILE["llm"]
SYSTEM = """You answer questions about research papers using ONLY the numbered context passages.
Rules:
1. Use only facts from the context. Do not use outside knowledge.
2. After each sentence that uses a passage, add its number in square brackets, for example [2]. Use only numbers that appear in the context.
3. Refer to a paper only by its title. Never write the name of any person: no authors, no "et al.", no researcher names.
4. If the context does not answer the question, reply exactly: "The library does not contain an answer to this question."
"""

NUM_PREDICT = PROFILE["num_predict"]  # caps answer length; writing is slow on CPU
NUM_THREAD = PROFILE["num_thread"]  # CPU: one per thread, measured faster; GPU: Ollama default
TAIL = 60  # chars held back so author patterns split across tokens get scrubbed
MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


class LLMError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def build_messages(question, hits):
    blocks = [
        f"[{n}] Title: {h['title']}\n"
        + "\n".join(f"Section: {p['section'] or 'unknown'} | Page: {p['page']}\n{p['text']}" for p in h["passages"])
        for n, h in enumerate(hits, 1)
    ]
    user = "Context:\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def mark_cited(answer, sources):
    used = {int(n) for m in MARKER.findall(answer) for n in m.split(",")}
    for s in sources:
        s["cited"] = s["n"] in used


def chat_stream(messages):
    options = {"temperature": 0.1, "num_ctx": 4096, "num_predict": NUM_PREDICT}
    if NUM_THREAD:
        options["num_thread"] = NUM_THREAD
    body = {"model": MODEL, "messages": messages, "stream": True, "options": options}
    try:
        with httpx.stream("POST", f"{OLLAMA}/api/chat", json=body, timeout=180) as r:
            if r.status_code != 200:
                raise LLMError("LLM_UNAVAILABLE", f"Ollama cannot use the model. Run: ollama pull {MODEL}")
            for line in r.iter_lines():
                if line:
                    yield json.loads(line)["message"]["content"]
    except httpx.TimeoutException:
        raise LLMError("LLM_TIMEOUT", "The model took longer than 180 seconds.") from None
    except httpx.HTTPError:
        raise LLMError("LLM_UNAVAILABLE", f"Ollama does not answer. Run: ollama pull {MODEL}") from None


def scrubbed_pieces(pieces):
    buf = ""
    for p in pieces:
        buf = scrub_authors(buf + p)  # scrub first: a pattern across the cut is whole here
        cut = buf.rfind(" ", 0, len(buf) - TAIL)
        cut = max(cut, buf.rfind("\n", 0, len(buf) - TAIL))
        if cut >= 0:
            yield buf[: cut + 1]
            buf = buf[cut + 1:]
    if buf:
        yield buf


def stream(question, hits):
    pieces = chat_stream(build_messages(question, hits))
    first = next(pieces, "")  # raises LLMError now, before any event
    return events(chain([first], pieces), hits)


def events(pieces, hits):
    raw = []

    def tap():
        for p in pieces:
            raw.append(p)
            yield p

    for text in scrubbed_pieces(tap()):
        yield {"type": "token", "text": text}
    sources = [
        {"n": n, "document_id": h["doc_id"], "title": h["title"], "section": h["section"],
         "page": h["page"], "score": round(h["score"], 2), "snippet": h["text"][:300]}
        for n, h in enumerate(hits, 1)
    ]
    answer = scrub_authors("".join(raw)).strip()
    mark_cited(answer, sources)
    yield {"type": "done", "answer": answer, "sources": sources, "model": MODEL}


def ask(question, hits):
    *_, done = stream(question, hits)
    return {k: v for k, v in done.items() if k != "type"}
