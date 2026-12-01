import contextlib
import json

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from demo.backend import answer as answer_mod
from demo.backend import app as app_mod
from demo.backend.answer import build_messages, mark_cited
from demo.backend.ingest import MAX_BYTES, IngestError, chunk_pages, clean_pages, scrub_authors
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


def test_clean_skips_references_entry_in_table_of_contents():
    toc = "Design Calculation 33\nWiring Diagram 43\nConclusion 87\nREFERENCES\n91\nAPPENDIXES 95"
    out = clean_pages(["Abstract a", toc, "body\nREFERENCE\nRoe, J. (2011).", "Appendix"])
    assert out == [["Abstract a"], toc.splitlines(), ["body"]]


def test_clean_singular_reference_only_in_capitals():
    assert clean_pages(["Abstract a\nReference\nDHT22\nbody"]) == [["Abstract a", "Reference", "DHT22", "body"]]
    assert clean_pages(["Abstract a\nREFERENCE\nRoe"]) == [["Abstract a"]]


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
    hits = [{"title": "T", "passages": [{"section": None, "page": 3, "text": "chunk"},
                                         {"section": "2 Method", "page": 5, "text": "more"}]}]
    msgs = build_messages("Q?", hits)
    assert "[1] Title: T\nSection: unknown | Page: 3\nchunk\nSection: 2 Method | Page: 5\nmore" in msgs[1]["content"]
    assert msgs[1]["content"].endswith("Question: Q?")
    assert "Never write the name of any person" in msgs[0]["content"]


def test_store_search_roundtrip(tmp_path):
    s = Store(tmp_path)
    doc = {"id": "a", "title": "T", "filename": "a.pdf", "pages": 1, "chunks": 2}
    chunks = [{"text": "one", "section": None, "page": 1}, {"text": "two", "section": "X", "page": 1}]
    s.add(doc, chunks, np.eye(2, 384, dtype="float32"))
    hits = Store(tmp_path).search(np.eye(1, 384, 1, dtype="float32")[0], 1)
    assert hits[0]["text"] == "two" and hits[0]["title"] == "T"
    assert Store(tmp_path).has("a")


def test_two_processes_on_one_library_keep_both_documents(tmp_path):
    server, seed = Store(tmp_path), Store(tmp_path)  # e.g. uvicorn and make seed
    v = np.zeros((1, 384), dtype="float32")
    server.add({"id": "up", "title": "U", "filename": "u.pdf"}, [{"text": "u", "section": None, "page": 1}], v)
    seed.add({"id": "sd", "title": "S", "filename": "s.pdf"}, [{"text": "s", "section": None, "page": 1}], v)
    seed.retitle({"u.pdf": "U2"})
    disk = Store(tmp_path)
    assert [(d["id"], d["title"]) for d in disk.docs] == [("up", "U2"), ("sd", "S")]
    assert [c["text"] for c in disk.chunks] == ["u", "s"] and disk.vectors.shape == (2, 384)
    with pytest.raises(IngestError):
        server.add({"id": "sd", "title": "S", "filename": "s.pdf"}, [], np.zeros((0, 384)))


def test_server_lists_documents_another_process_added(client, tmp_path):
    seed = Store(tmp_path)  # the client fixture's server store uses the same folder
    seed.add({"id": "sd", "title": "S", "filename": "s.pdf"}, [], np.zeros((0, 384)))
    assert [d["id"] for d in client.get("/api/documents").json()["documents"]] == ["sd"]
    assert client.get("/api/health").json()["documents"] == 1


def test_search_returns_one_passage_per_document(tmp_path):
    s = Store(tmp_path)
    q = np.eye(1, 384, dtype="float32")[0]
    a_vecs = np.array([q, q * 0.9, q * 0.8], dtype="float32")  # doc A holds the top 3 passages
    s.add({"id": "A", "title": "TA", "filename": "a.pdf"},
          [{"text": t, "section": None, "page": n} for n, t in enumerate(["a1", "a2", "a3"], 1)], a_vecs)
    s.add({"id": "B", "title": "TB", "filename": "b.pdf"}, [{"text": "b1", "section": None, "page": 1}],
          [q * 0.5])
    hits = s.search(q, 5)
    assert [(h["doc_id"], h["text"]) for h in hits] == [("A", "a1"), ("B", "b1")]
    assert [p["text"] for p in hits[0]["passages"]] == ["a1", "a2", "a3"]
    assert [h["doc_id"] for h in s.search(q, 1)] == ["A"]


def test_search_passage_budget_keeps_each_best_passage(tmp_path, monkeypatch):
    from demo.backend import store as store_mod

    monkeypatch.setattr(store_mod, "MAX_PASSAGES", 3)
    s = Store(tmp_path)
    q = np.eye(1, 384, dtype="float32")[0]
    s.add({"id": "A", "title": "TA", "filename": "a.pdf"},
          [{"text": f"a{n}", "section": None, "page": n} for n in (1, 2, 3)], [q, q * 0.9, q * 0.8])
    s.add({"id": "B", "title": "TB", "filename": "b.pdf"},
          [{"text": f"b{n}", "section": None, "page": n} for n in (1, 2)], [q * 0.85, q * 0.7])
    hits = s.search(q, 2)  # ranking: a1 a2 b1 a3 b2; budget 3 keeps a1, b1, then a2
    assert [[p["text"] for p in h["passages"]] for h in hits] == [["a1", "a2"], ["b1"]]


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
    r = client.post("/api/documents?filename=a.pdf", content=b"%PDF-" + b"0" * MAX_BYTES)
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
    assert r.json() == {"status": "ok", "documents": 0, "chunks": 0, "llm": "llama3.2:3b", "llm_ready": False,
                        "device": "cpu", "embedder": "BAAI/bge-small-en-v1.5"}


# ---- device profile ----
def test_pick_env_wins_over_detection():
    from demo.backend.device import CPU, GPU, pick

    assert pick({"AKITA_DEVICE": "cpu"}, gpu=lambda: True) is CPU
    assert pick({"AKITA_DEVICE": " GPU "}, gpu=lambda: False) is GPU
    assert pick({}, gpu=lambda: True) is GPU
    assert pick({}, gpu=lambda: False) is CPU
    with pytest.raises(ValueError):
        pick({"AKITA_DEVICE": "cuda"})


def test_store_rejects_vectors_of_other_dim(tmp_path):
    np.save(tmp_path / "vectors.npy", np.zeros((2, 1024), dtype="float32"))
    with pytest.raises(RuntimeError, match="Seed this store again"):
        Store(tmp_path)


def gpu_embed(monkeypatch, handler):
    from demo.backend import store as store_mod
    from demo.backend.device import GPU

    monkeypatch.setattr(store_mod, "PROFILE", GPU)
    monkeypatch.setattr(store_mod.httpx, "post", handler)
    return store_mod


def test_gpu_query_has_instruction_and_passages_do_not(monkeypatch):
    sent = []

    def post(url, json, timeout):
        sent.append(json)
        return httpx.Response(200, json={"embeddings": [[3.0, 4.0]] * len(json["input"])})

    store_mod = gpu_embed(monkeypatch, post)
    assert np.allclose(store_mod.embed_query("why?"), [0.6, 0.8])
    assert store_mod.embed_passages(["a", "b"]).shape == (2, 2)
    assert sent[0]["model"] == "qwen3-embedding:0.6b"
    assert sent[0]["input"][0].startswith("Instruct: ") and sent[0]["input"][0].endswith("\nQuery:why?")
    assert sent[1]["input"] == ["a", "b"]


def test_gpu_embedder_down_is_503(seeded, monkeypatch):
    from demo.backend import store as store_mod

    def post(*a, **kw):
        raise httpx.ConnectError("x")

    gpu_embed(monkeypatch, post)
    monkeypatch.setattr(app_mod, "embed_query", store_mod.embed_query)
    r = seeded.post("/api/ask", json={"question": "hi"})
    assert (r.status_code, code(r)) == (503, "LLM_UNAVAILABLE")
    gpu_embed(monkeypatch, lambda *a, **kw: httpx.Response(404))
    assert seeded.post("/api/ask", json={"question": "hi"}).status_code == 503


def test_ingest_error_has_code():
    assert IngestError("NO_TEXT", "m").code == "NO_TEXT"


def fake_ollama(monkeypatch, lines, fail_after=None, status=200):
    class Resp:
        status_code = status

        def iter_lines(self):
            for i, line in enumerate(lines):
                if fail_after is not None and i == fail_after:
                    raise httpx.ReadTimeout("x")
                yield line

    @contextlib.contextmanager
    def stream(*a, **kw):
        if status == -1:
            raise httpx.ConnectError("x")
        yield Resp()

    monkeypatch.setattr(answer_mod.httpx, "stream", stream)


def chat_lines(*pieces):
    out = [json.dumps({"message": {"content": p}, "done": False}) for p in pieces]
    return out + [json.dumps({"message": {"content": ""}, "done": True})]


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    s = Store(tmp_path)
    doc = {"id": "a", "title": "T", "filename": "a.pdf", "pages": 1, "chunks": 1}
    s.add(doc, [{"text": "body", "section": "S", "page": 2}], np.array([[1, 0]], dtype="float32"))
    monkeypatch.setattr(app_mod, "store", s)
    monkeypatch.setattr(app_mod, "embed_query", lambda q: np.array([1, 0], dtype="float32"))
    return TestClient(app_mod.app)


def events(r):
    return [json.loads(line) for line in r.text.splitlines()]


def test_stream_event_order_and_done_shape(seeded, monkeypatch):
    fake_ollama(monkeypatch, chat_lines("It works ", "[1]."))
    r = seeded.post("/api/ask/stream", json={"question": "q"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    ev = events(r)
    assert [e["type"] for e in ev[:-1]] == ["token"] * (len(ev) - 1) and ev[-1]["type"] == "done"
    assert "".join(e["text"] for e in ev[:-1]).strip() == "It works [1]."
    done = ev[-1]
    assert done["answer"] == "It works [1]." and done["model"] == "llama3.2:3b"
    assert done["sources"][0]["n"] == 1 and done["sources"][0]["cited"] is True


def test_stream_uncited_source_flag(seeded, monkeypatch):
    fake_ollama(monkeypatch, chat_lines("No marker."))
    assert events(seeded.post("/api/ask/stream", json={"question": "q"}))[-1]["sources"][0]["cited"] is False


def test_stream_never_emits_split_author_name(seeded, monkeypatch):
    long = "Intro sentence that is quite long so the buffer flushes early. "
    fake_ollama(monkeypatch, chat_lines(long * 3 + "As Smith et", " al. (2020) showed, it works. ", long * 3))
    r = seeded.post("/api/ask/stream", json={"question": "q"})
    assert "Smith" not in r.text
    ev = events(r)
    assert len([e for e in ev if e["type"] == "token"]) > 1
    assert "prior work" in ev[-1]["answer"]


def test_stream_error_event_when_stream_breaks(seeded, monkeypatch):
    fake_ollama(monkeypatch, chat_lines("Hello ", "there"), fail_after=1)
    r = seeded.post("/api/ask/stream", json={"question": "q"})
    assert r.status_code == 200
    ev = events(r)
    assert ev[-1]["type"] == "error" and ev[-1]["code"] == "LLM_TIMEOUT"
    assert all(e["type"] != "done" for e in ev)


def test_stream_unavailable_before_token_is_http_error(seeded, monkeypatch):
    fake_ollama(monkeypatch, [], status=-1)
    r = seeded.post("/api/ask/stream", json={"question": "q"})
    assert (r.status_code, code(r)) == (503, "LLM_UNAVAILABLE")


def test_stream_validation_matches_ask(client):
    assert code(client.post("/api/ask/stream", json={"question": " "})) == "EMPTY_QUESTION"
    assert code(client.post("/api/ask/stream", json={"question": "hi"})) == "EMPTY_LIBRARY"


def test_ask_json_contract_unchanged(seeded, monkeypatch):
    fake_ollama(monkeypatch, chat_lines("Fine [1]."))
    r = seeded.post("/api/ask", json={"question": "q"})
    assert set(r.json()) == {"answer", "sources", "model"} and r.json()["answer"] == "Fine [1]."


def token_texts(pieces):
    hits = [{"doc_id": "a", "title": "T", "section": None, "page": 1, "score": 1.0, "text": "body"}]
    return [e["text"] for e in answer_mod.events(iter(pieces), hits) if e["type"] == "token"]


def test_long_sentence_streams_in_several_token_events():
    sentence = "word " * 60  # one 300-char sentence with no boundary
    assert len(token_texts(list(sentence))) > 1


@pytest.mark.parametrize("name", ["Smith et al. (2020)", "Smith and Jones (2019)"])
def test_split_author_pattern_never_emitted(name):
    filler = "some long words that fill the buffer past the held back tail so text flushes "
    text = filler + "as " + name + " showed " + filler
    for i in range(len(text) + 1):
        out = "".join(token_texts([text[:i], text[i:]]))
        assert "Smith" not in out and "Jones" not in out, i
    out = "".join(token_texts(list(text)))  # one char per token
    assert "Smith" not in out and "prior work" in out


def fake_pdf(monkeypatch, pages, store_mod_embed=True):
    """Stub PDF parsing and the embedder so upload tests run offline."""
    from demo.backend import store as store_mod

    class Pdf(list):
        def get_metadata_dict(self):
            return {}

    monkeypatch.setattr(store_mod, "open_pdf", lambda data: Pdf(range(len(pages))))
    monkeypatch.setattr(store_mod, "extract_pages", lambda pdf: pages)
    sizes = []

    def embed(texts):
        sizes.append(len(texts))
        return np.ones((len(texts), 384), dtype="float32")

    monkeypatch.setattr(store_mod, "embed_passages", embed)
    return sizes


def upload_stream(client, body=b"%PDF-x", name="n.pdf"):
    return client.post(f"/api/documents/stream?filename={name}", content=body)


def test_upload_stream_event_order_and_done_shape(client, monkeypatch):
    sizes = fake_pdf(monkeypatch, ["Abstract " + "word " * 3000])
    r = upload_stream(client)
    assert r.headers["content-type"].startswith("application/x-ndjson")
    evs = events(r)
    n = evs[1]["message"].split()[2]
    assert evs[0] == {"type": "progress", "stage": "reading", "message": "Reading 1 page"}
    assert evs[1]["stage"] == "splitting" and evs[1]["message"] == f"Split into {n} passages"
    emb = [e for e in evs if e.get("stage") == "embedding"]
    assert [e["done"] for e in emb] == sorted({e["done"] for e in emb})
    assert emb[-1]["done"] == emb[-1]["total"] == int(n) and len(emb) > 1
    assert sizes[0] == 16
    assert [e.get("stage") for e in evs[-3:-1]] == ["embedding", "saving"]
    assert [e["type"] for e in evs].count("done") == 1 and evs[-1]["type"] == "done"
    doc = evs[-1]["document"]
    assert doc == client.get("/api/documents").json()["documents"][0]
    assert set(doc) == {"id", "title", "filename", "pages", "chunks", "added_at"}


def test_upload_stream_pre_stream_errors_are_http(client, monkeypatch):
    assert code(client.post("/api/documents/stream", content=b"%PDF-1")) == "MISSING_FILENAME"
    r = upload_stream(client, b"hello")
    assert (r.status_code, code(r)) == (400, "NOT_PDF")
    r = upload_stream(client, b"%PDF-" + b"0" * MAX_BYTES)
    assert (r.status_code, code(r)) == (413, "TOO_LARGE")
    fake_pdf(monkeypatch, ["Abstract body"])
    assert upload_stream(client).status_code == 200
    r = upload_stream(client)
    assert (r.status_code, code(r)) == (409, "DUPLICATE")


def test_upload_stream_no_text_is_error_event(client, monkeypatch):
    fake_pdf(monkeypatch, ["   "])
    evs = events(upload_stream(client))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "NO_TEXT"
    assert not any(e["type"] == "done" for e in evs)
    assert client.get("/api/documents").json()["documents"] == []


def test_upload_stream_failure_leaves_store_unchanged(client, monkeypatch):
    from demo.backend import store as store_mod

    fake_pdf(monkeypatch, ["Abstract body"])
    monkeypatch.setattr(store_mod, "embed_passages", lambda t: 1 / 0)
    evs = events(upload_stream(client))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "INGEST_FAILED"
    assert client.get("/api/documents").json()["documents"] == []


def test_upload_stream_duplicate_rechecked_before_save(client, monkeypatch):
    from demo.backend import store as store_mod

    fake_pdf(monkeypatch, ["Abstract body"])
    real = store_mod.embed_passages

    def racing(texts):
        app_mod.store.add({"id": store_mod.pdf_id(b"%PDF-x"), "title": "T", "filename": "o.pdf"},
                          [], np.zeros((0, 384), dtype="float32"))
        return real(texts)

    monkeypatch.setattr(store_mod, "embed_passages", racing)
    evs = events(upload_stream(client))
    assert evs[-1]["type"] == "error" and evs[-1]["code"] == "DUPLICATE"
    assert len(client.get("/api/documents").json()["documents"]) == 1


# ---- title rule ----
from demo.backend import ingest as ingest_mod  # noqa: I001

@pytest.mark.parametrize("t", [
    "arXiv:2504.14689v1  [cs.HC]  20 Apr 2025", "Two words", "paper_final.pdf draft here",
    "Microsoft Word - thesis draft", "Untitled document number 1", "doi 10.1109/xyz abc",
    "https://example.com/some/paper", "IEEE TRANSACTIONS ON AUTOMATIC CONTROL", "Accepted version of this work",
    "AUTHOR COPY of the paper", "Preprint submitted to a journal", "Proceedings of the 2020 Conference",
    "12 34 56 78 90 -- 11", "Alice Smith, Bob Jones and Carol Lee", "Dept of Physics at Some University",
    "contact me at a@b.com please", "word " * 31,
])
def test_bad_title_rejects(t):
    assert ingest_mod.bad_title(t)


def test_bad_title_rejects_filename_stem():
    assert not ingest_mod.bad_title("my own paper title", "other_name.pdf")
    assert ingest_mod.bad_title("my own paper title", "My_Own_Paper_Title.pdf")


@pytest.mark.parametrize("t", [
    "Attention Is All You Need", "Planning, Acting, and Learning in Robots",
    "Sampling-based Learning Control for Quantum Systems with Uncertainties",
])
def test_bad_title_accepts(t):
    assert not ingest_mod.bad_title(t)


class MetaPdf:
    def __init__(self, title=""):
        self.title = title

    def get_metadata_dict(self):
        return {"Title": self.title}


def title_order(monkeypatch, big=None, meta="", pages=("",), param=None):
    monkeypatch.setattr(ingest_mod, "big_font_title", lambda pdf: big)
    return ingest_mod.get_title(MetaPdf(meta), "file_x.pdf", param, list(pages))


def test_title_param_wins(monkeypatch):
    assert title_order(monkeypatch, big="Big Font Title Here", meta="Good Meta Title Here", param=" Mine ") == "Mine"


def test_title_metadata_before_font(monkeypatch):
    assert title_order(monkeypatch, big="Big Font Title Here", meta="Good Meta Title Here") == "Good Meta Title Here"


def test_title_bad_metadata_falls_to_font(monkeypatch):
    assert title_order(monkeypatch, big="Big Font Title Here", meta="arXiv:2504.14689v1 [cs.HC]") == "Big Font Title Here"


def test_title_bad_font_falls_to_first_line(monkeypatch):
    page = "IEEE TRANSACTIONS ON X\n\nA Plausible First Line\nmore text here now"
    assert title_order(monkeypatch, big="Alice Smith, Bob Jones", pages=[page]) == "A Plausible First Line"


def test_title_falls_to_stem(monkeypatch):
    assert title_order(monkeypatch, pages=["a\nb"]) == "file_x"


def test_big_font_title_survives_unreadable_pdf():
    assert ingest_mod.big_font_title(MetaPdf()) is None


def test_retitle_changes_only_bad_titles(tmp_path, monkeypatch):
    from demo.backend import retitle as rt

    bad, good = "arXiv:1 [cs.HC] 20 Apr 2025", "A Perfectly Good Title"
    (tmp_path / "s").mkdir()
    docs = [{"id": str(i), "title": t, "filename": f"f{i}.pdf"} for i, t in enumerate([bad, good])]
    (tmp_path / "s" / "documents.json").write_text(json.dumps(docs))
    (tmp_path / "pdfs").mkdir()
    for n in ("f0.pdf", "f1.pdf"):
        (tmp_path / "pdfs" / n).write_bytes(b"%PDF-x")
    monkeypatch.setattr(rt, "open_pdf", lambda data: MetaPdf("Real New Title Here"))
    monkeypatch.setattr(rt, "extract_pages", lambda pdf: [""])
    args = ["--store", str(tmp_path / "s"), "--pdfs", str(tmp_path / "pdfs")]
    assert rt.plan(Store(tmp_path / "s"), tmp_path / "pdfs") == [("f0.pdf", bad, "Real New Title Here")]
    titles = lambda: [d["title"] for d in Store(tmp_path / "s").docs] 
    rt.main(args)
    assert titles() == [bad, good]  # dry run writes nothing
    rt.main(args + ["--apply"])
    assert titles() == ["Real New Title Here", good]


# ---- original PDF ----
def test_pdf_saved_on_add_and_served_inline(client):
    pdf = b"%PDF-1.4 fake"
    doc = {"id": "abc", "title": "T", "filename": "paper.pdf"}
    app_mod.store.add(doc, [], np.zeros((0, 384), dtype="float32"), pdf)
    r = client.get("/api/documents/abc/pdf")
    assert r.status_code == 200 and r.content == pdf
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")


def test_pdf_falls_back_to_seed_file_only_when_bytes_match(client, tmp_path, monkeypatch):
    from demo.backend import store as store_mod

    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "a.pdf").write_bytes(b"%PDF-seed")
    monkeypatch.setattr(store_mod, "PDFS", seed)
    s = app_mod.store
    s.add({"id": store_mod.pdf_id(b"%PDF-seed"), "title": "A", "filename": "a.pdf"}, [], np.zeros((0, 384)))
    s.add({"id": "other", "title": "B", "filename": "../seed/a.pdf"}, [], np.zeros((0, 384)))
    assert client.get(f"/api/documents/{store_mod.pdf_id(b'%PDF-seed')}/pdf").content == b"%PDF-seed"
    r = client.get("/api/documents/other/pdf")
    assert (r.status_code, code(r)) == (404, "PDF_NOT_FOUND")
    assert code(client.get("/api/documents/missing/pdf")) == "PDF_NOT_FOUND"


# ---- seed ----
def test_seed_finds_pdfs_in_any_case_and_sends_only_arxiv_ids(tmp_path):
    from demo.backend.seed import ARXIV_ID, pdf_files

    for name in ["a.pdf", "B~1.PDF", "notes.txt"]:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    assert [p.name for p in pdf_files(tmp_path)] == ["B~1.PDF", "a.pdf"]
    assert [s for s in ["2305.07875v3", "1507.07190", "1 - MANUSCRIPT", "2C_DEV~1"] if ARXIV_ID.match(s)] == \
        ["2305.07875v3", "1507.07190"]
