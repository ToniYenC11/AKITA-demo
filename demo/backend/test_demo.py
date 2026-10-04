import numpy as np
import pytest
from fastapi.testclient import TestClient

from demo.backend import app as app_mod
from demo.backend.answer import build_messages, mark_cited
from demo.backend.ingest import IngestError, chunk_pages, clean_pages, scrub_authors
from demo.backend.store import Store


def test_scrub_email():
    assert scrub_authors("mail a.b@uni.edu now") == "mail [email removed] now"


def test_scrub_et_al_variants():
    assert scrub_authors("Vaswani et al. (2017) show") == "prior work show"
    assert scrub_authors("(Vaswani et al., 2017)") == "(prior work)"
    assert scrub_authors("Smith and Jones et al. found") == "prior work found"


def test_scrub_and_year():
    assert scrub_authors("Smith and Jones (2019) found") == "prior work found"


def test_clean_drops_author_block_before_abstract():
    page1 = "Title\nJane Roe, John Doe\nAbstract We study X.\nMore text."
    out = clean_pages([page1])
    assert out[0] == ["Abstract We study X.", "More text."]


def test_clean_keeps_page1_when_no_abstract():
    assert clean_pages(["Title\nBody"])[0] == ["Title", "Body"]


def test_clean_drops_references_and_later_pages():
    pages = ["Abstract a\nbody", "text\nReferences\n[1] Roe, J.", "[2] Doe, J."]
    out = clean_pages(pages)
    assert out == [["Abstract a", "body"], ["text"]]


def test_clean_references_with_number_prefix():
    out = clean_pages(["Abstract a\n7. REFERENCES\n[1] Roe"])
    assert out == [["Abstract a"]]


def test_chunk_size_overlap_and_page():
    line = "x" * 100
    lines = [line] * 25  # 2,499 chars with newlines
    chunks = chunk_pages([lines, ["second page"]])
    assert all(len(c["text"]) <= 1000 for c in chunks)
    assert chunks[0]["text"][-150:] == chunks[1]["text"][:150]
    assert [c["page"] for c in chunks][-1] == 2
    assert all(c["page"] == 1 for c in chunks[:-1])


def test_heading_rule_and_carry_over():
    chunks = chunk_pages([["intro words", "3.2 Training Setup", "body"], ["more"]])
    assert chunks[0]["section"] is None
    assert chunks[1]["section"] == "3.2 Training Setup"
    assert chunks[1]["page"] == 2


def test_named_heading_case_insensitive():
    chunks = chunk_pages([["RESULTS", "numbers"]])
    assert chunks[0]["section"] == "RESULTS"


def test_mark_cited_parses_markers():
    sources = [{"n": 1}, {"n": 2}, {"n": 3}]
    mark_cited("A [1]. B [3, 2]. C [9].", sources)
    assert [s["cited"] for s in sources] == [True, True, True]
    sources = [{"n": 1}, {"n": 2}]
    mark_cited("A [2].", sources)
    assert [s["cited"] for s in sources] == [False, True]


def test_build_messages_has_no_author_field():
    hits = [{"title": "T", "section": None, "page": 3, "text": "chunk"}]
    msgs = build_messages("Q?", hits)
    assert "[1] Title: T | Section: unknown | Page: 3\nchunk" in msgs[1]["content"]
    assert msgs[1]["content"].endswith("Question: Q?")
    assert "Never write the name of any person" in msgs[0]["content"]


def test_store_search_roundtrip(tmp_path):
    s = Store(tmp_path)
    doc = {"id": "a", "title": "T", "filename": "a.pdf", "pages": 1, "chunks": 2}
    chunks = [{"text": "one", "section": None, "page": 1}, {"text": "two", "section": "X", "page": 1}]
    s.add(doc, chunks, np.array([[1, 0], [0, 1]], dtype="float32"))
    hits = Store(tmp_path).search(np.array([0, 1], dtype="float32"), 1)
    assert hits[0]["text"] == "two" and hits[0]["title"] == "T"
    assert Store(tmp_path).has("a")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "store", Store(tmp_path))
    return TestClient(app_mod.app)


def code(r):
    return r.json()["detail"]["code"]


def test_upload_errors(client):
    assert code(client.post("/api/documents", content=b"%PDF-1")) == "MISSING_FILENAME"
    r = client.post("/api/documents?filename=a.pdf", content=b"hello")
    assert (r.status_code, code(r)) == (400, "NOT_PDF")
    r = client.post("/api/documents?filename=a.pdf", content=b"%PDF-" + b"0" * 26_214_400)
    assert (r.status_code, code(r)) == (413, "TOO_LARGE")
    r = client.post("/api/documents?filename=a.pdf", content=b"%PDF-broken")
    assert (r.status_code, code(r)) == (400, "NOT_PDF")


def test_ask_errors(client):
    assert code(client.post("/api/ask", json={"question": "  "})) == "EMPTY_QUESTION"
    assert code(client.post("/api/ask", json={"question": "x" * 1001})) == "QUESTION_TOO_LONG"
    r = client.post("/api/ask", json={"question": "hi"})
    assert (r.status_code, code(r)) == (409, "EMPTY_LIBRARY")
    assert client.post("/api/ask", json={"question": "hi", "k": 11}).status_code == 422


def test_health_survives_ollama_down(client, monkeypatch):
    monkeypatch.setattr(app_mod, "OLLAMA", "http://127.0.0.1:1")
    r = client.get("/api/health")
    assert r.json() == {"status": "ok", "documents": 0, "chunks": 0, "llm": "llama3.2:3b", "llm_ready": False}


def test_ingest_error_has_code():
    assert IngestError("NO_TEXT", "m").code == "NO_TEXT"
