import re

import httpx

from .ingest import scrub_authors

OLLAMA = "http://127.0.0.1:11434"
MODEL = "llama3.2:3b"
SYSTEM = """You answer questions about research papers using ONLY the numbered context passages.
Rules:
1. Use only facts from the context. Do not use outside knowledge.
2. After each sentence that uses a passage, add its number in square brackets, for example [2]. Use only numbers that appear in the context.
3. Refer to a paper only by its title. Never write the name of any person: no authors, no "et al.", no researcher names.
4. If the context does not answer the question, reply exactly: "The library does not contain an answer to this question."
5. Keep the answer under 200 words."""
MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


class LLMError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def build_messages(question, hits):
    blocks = [
        f"[{n}] Title: {h['title']} | Section: {h['section'] or 'unknown'} | Page: {h['page']}\n{h['text']}"
        for n, h in enumerate(hits, 1)
    ]
    user = "Context:\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def mark_cited(answer, sources):
    used = {int(n) for m in MARKER.findall(answer) for n in m.split(",")}
    for s in sources:
        s["cited"] = s["n"] in used


def chat(messages):
    try:
        r = httpx.post(
            f"{OLLAMA}/api/chat",
            json={"model": MODEL, "messages": messages, "stream": False,
                  "options": {"temperature": 0.1, "num_ctx": 4096}},
            timeout=180,
        )
    except httpx.TimeoutException:
        raise LLMError("LLM_TIMEOUT", "The model took longer than 180 seconds.") from None
    except httpx.HTTPError:
        raise LLMError("LLM_UNAVAILABLE", f"Ollama does not answer. Run: ollama pull {MODEL}") from None
    if r.status_code != 200:
        raise LLMError("LLM_UNAVAILABLE", f"Ollama cannot use the model. Run: ollama pull {MODEL}")
    return r.json()["message"]["content"]


def ask(question, hits):
    answer = scrub_authors(chat(build_messages(question, hits))).strip()
    sources = [
        {"n": n, "document_id": h["doc_id"], "title": h["title"], "section": h["section"],
         "page": h["page"], "score": round(h["score"], 2), "snippet": h["text"][:300]}
        for n, h in enumerate(hits, 1)
    ]
    mark_cited(answer, sources)
    return {"answer": answer, "sources": sources, "model": MODEL}
