"""Tests for the LLM A/B harness, with a fake Ollama."""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
from pathlib import Path

import httpx
import pytest
import yaml

from evaluation import ab_llm
from evaluation.ab_llm import NOT_FOUND_TEXT, Ollama, UsageError

PROMPT_WITH_REFUSAL = f"Answer from passages. If none fit, reply: {NOT_FOUND_TEXT}"


@pytest.fixture(autouse=True)
def d26_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend D-26 is in the production prompt."""
    monkeypatch.setattr(ab_llm, "SYSTEM_PROMPT", PROMPT_WITH_REFUSAL)
    monkeypatch.setattr(ab_llm, "gpu_name", lambda: "FakeGPU, 32768 MiB")


def _golden(path: Path, answerable: int = 10, unanswerable: int = 5) -> Path:
    """Write a golden file with the given counts."""
    cases = [{"id": f"a{i}", "question": f"answerable {i}?"} for i in range(answerable)]
    cases += [{"id": f"u{i}", "question": f"unanswerable {i}?", "kind": "unanswerable"}
              for i in range(unanswerable)]
    path.write_text(yaml.safe_dump(cases))
    return path


def _context(n: int) -> dict:
    """One frozen passage as JSON."""
    return {"chunk_id": f"doc:{n}", "text": f"Passage {n} text.", "doc_id": "doc",
            "source_path": "paper.pdf", "heading_path": ["2 Methods"], "page_no": n,
            "rerank_score": 1.0, "expanded": False}


@pytest.fixture
def run(tmp_path: Path) -> tuple[Path, Path]:
    """A run folder with contexts.jsonl and its golden."""
    golden = _golden(tmp_path / "golden.yaml")
    sha = hashlib.sha256(golden.read_bytes()).hexdigest()
    cases = yaml.safe_load(golden.read_text())
    folder = tmp_path / "run"
    folder.mkdir()
    rows = [{"qid": c["id"], "question": c["question"],
             "kind": c.get("kind", "answerable"),
             "contexts": [] if c["id"] == "u4" else [_context(1), _context(2)],
             "config": {"num_ctx": 6656}, "golden_sha256": sha} for c in cases]
    ab_llm.write_jsonl(folder / "contexts.jsonl", rows)
    return folder, golden


def _stream(*events: dict) -> bytes:
    """NDJSON body from events."""
    return b"".join(json.dumps(e).encode() + b"\n" for e in events)


def _done(content: str = "", **extra) -> dict:
    """Final stream line with Ollama counters."""
    return {"message": {"content": content}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 1000, "prompt_eval_duration": 500_000_000,
            "eval_count": 100, "eval_duration": 2_000_000_000, "load_duration": 1, **extra}


class FakeOllama:
    """Routes Ollama endpoints to scripted replies."""

    def __init__(self, reply=None, chat_status: int = 200, chat_detail: str = ""):
        self.reply = reply or (lambda model, question: "Claim [1].")
        self.chat_status = chat_status
        self.chat_detail = chat_detail
        self.requests: list[dict] = []
        self.unloaded: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.0-test"})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [
                {"name": m, "model": m, "digest": f"d-{m}", "size": 6 * 1024**3,
                 "size_vram": 6 * 1024**3} for m in ("m-inc", "m-ch")]})
        if path == "/api/generate":
            self.unloaded.append(json.loads(request.content)["model"])
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        self.requests.append(body)
        if self.chat_status != 200:
            status, self.chat_status = self.chat_status, 200
            return httpx.Response(status, text=self.chat_detail)
        question = body["messages"][1]["content"].rsplit("Question: ", 1)[1]
        return httpx.Response(200, content=_stream(
            {"message": {"content": self.reply(body["model"], question)}, "done": False},
            _done()))


def _client(fake: FakeOllama) -> Ollama:
    """Ollama client wired to the fake server."""
    return Ollama("http://ollama.test", client=httpx.Client(transport=httpx.MockTransport(fake)))


def test_stream_parse_and_ttft_skip_thinking() -> None:
    """TTFT counts from the first content, not thinking."""
    body = _stream({"message": {"thinking": "hmm"}, "done": False},
                   {"message": {"thinking": " more"}, "done": False},
                   {"message": {"content": "Answer"}, "done": False},
                   _done(" [1]."))
    client = Ollama("http://ollama.test",
                    client=httpx.Client(transport=httpx.MockTransport(
                        lambda r: httpx.Response(200, content=body))),
                    clock=itertools.count().__next__)
    result = client.chat("m", [{"role": "user", "content": "q"}], 4096)
    assert result["raw_text"] == "Answer [1]."
    assert result["thinking"] == "hmm more"
    assert result["ttft_s"] == 3
    assert result["total_s"] == 5
    assert result["error"] is None


@pytest.mark.parametrize("raw, thinking, leak", [
    ("Answer [1].", "reasoning", True),
    ("reasoning</think>Answer [1].", "", True),
    ("<think>reasoning</think>Answer [1].", "", True),
    ("Answer [1].", "", False),
])
def test_think_leak(raw: str, thinking: str, leak: bool) -> None:
    """A thinking field or any think tag is a leak."""
    assert ab_llm.assess(raw, thinking, 2)["think_leak"] is leak


@pytest.mark.parametrize("raw, refusal", [
    (NOT_FOUND_TEXT, True),
    (f"{NOT_FOUND_TEXT} [1]", False),
    (f'"{NOT_FOUND_TEXT}"', False),
])
def test_exact_refusal(raw: str, refusal: bool) -> None:
    """Only the exact sentence is a refusal."""
    assert ab_llm.assess(raw, "", 2)["exact_refusal"] is refusal


def _m(**overrides) -> dict:
    """Metrics where challenger and incumbent tie."""
    base = {"n_answerable": 10, "n_unanswerable": 5, "answers_with_valid_citation": 9,
            "invalid_citations": 0, "supported": 8, "exact_refusals": 4, "false_refusals": 0,
            "think_leaks": 0, "ttft_p95": 4.0, "decode_tps_median": 40.0, "size_vram_gib": 6.0}
    return {**base, **overrides}


def test_tie_keeps_incumbent() -> None:
    """Equal results fail G4, so no switch."""
    result = ab_llm.gates(_m(), _m())
    assert not result["G4_groundedness"]
    assert not all(result.values())


@pytest.mark.parametrize("gate, passing, failing", [
    ("G1_thinking", {}, {"think_leaks": 1}),
    ("G2_refusal", {}, {"exact_refusals": 3}),
    ("G3_citations", {}, {"invalid_citations": 1}),
    ("G4_groundedness", {"supported": 10}, {"supported": 9}),
    ("G5_vram", {"size_vram_gib": 7.0}, {"size_vram_gib": 7.1}),
    ("G6_speed", {"ttft_p95": 5.0, "decode_tps_median": 32.0}, {"decode_tps_median": 31.9}),
])
def test_each_gate(gate: str, passing: dict, failing: dict) -> None:
    """Each gate passes and fails at its threshold."""
    inc = _m()
    assert ab_llm.gates(inc, _m(**passing))[gate] is True
    assert ab_llm.gates(inc, _m(**failing))[gate] is False


def test_g2_false_refusals_and_g6_ttft() -> None:
    """The second clause of G2 and G6 also bites."""
    inc = _m()
    assert not ab_llm.gates(inc, _m(false_refusals=1))["G2_refusal"]
    assert not ab_llm.gates(inc, _m(ttft_p95=5.1))["G6_speed"]


def test_p95_nearest_rank() -> None:
    """Nearest rank on 20 values is the 19th."""
    assert ab_llm.p95([float(i) for i in range(1, 21)]) == 19.0


def test_generate_then_score_end_to_end(run, tmp_path: Path) -> None:
    """Full flow gives a verdict and an experiments line."""
    folder, golden = run

    def reply(model: str, question: str) -> str:
        if question.startswith("unanswerable"):
            return NOT_FOUND_TEXT
        return "Claim [1]." if model == "m-inc" else "Claim [1][2]."

    fake = FakeOllama(reply)
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(fake), golden_path=golden)

    answers = ab_llm.read_jsonl(folder / "answers.jsonl")
    assert len(answers) == 30
    assert fake.unloaded == ["m-inc", "m-ch"]
    assert all(r["think"] is False and r["options"]["seed"] == 1234 for r in fake.requests)
    assert all(r["exact_refusal"] for r in answers if r["kind"] == "unanswerable")
    assert next(r for r in answers if r["qid"] == "u4")["n_contexts"] == 0

    with (folder / "judge.csv").open() as fh:
        sheet = list(csv.DictReader(fh))
    assert len(sheet) == 20
    for row in sheet:
        row["supported"] = "y"
    with (folder / "judge.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(sheet[0]))
        writer.writeheader()
        writer.writerows(sheet)

    experiments = tmp_path / "experiments.jsonl"
    assert ab_llm.score(folder, experiments_path=experiments) == "KEEP"
    summary = json.loads((folder / "summary.json").read_text())
    assert summary["gates"]["G4_groundedness"] is False
    assert len(experiments.read_text().splitlines()) == 2


def test_same_seed_same_sheet(run, tmp_path: Path) -> None:
    """Two runs give the same shuffle and key."""
    folder, golden = run
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)
    first = ((folder / "judge.csv").read_text(), (folder / "key.json").read_text())
    items = ab_llm.read_jsonl(folder / "contexts.jsonl")
    rows = ab_llm.read_jsonl(folder / "answers.jsonl")
    ab_llm.write_judge_sheet(folder, items, rows, ["m-inc", "m-ch"])
    assert ((folder / "judge.csv").read_text(), (folder / "key.json").read_text()) == first


def test_think_rejected_is_retried_without_think(run) -> None:
    """A 400 naming think retries without the field."""
    folder, golden = run
    fake = FakeOllama(chat_status=400, chat_detail="invalid option: think")
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(fake), golden_path=golden)
    info = json.loads((folder / "run.json").read_text())["models"]
    assert info["m-inc"]["think_param"] == "omitted"
    assert info["m-ch"]["think_param"] == "sent"
    assert "think" not in fake.requests[1]


def test_missing_model_exits_1(run) -> None:
    """HTTP 404 from Ollama is fatal."""
    folder, golden = run
    fake = FakeOllama(chat_status=404)
    with pytest.raises(ab_llm.FatalError, match="ollama pull m-inc"):
        ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(fake), golden_path=golden)


def test_exit2_small_golden(tmp_path: Path) -> None:
    """Too few questions stop before any work."""
    with pytest.raises(UsageError, match="9 answerable and 5"):
        ab_llm.load_golden(_golden(tmp_path / "g.yaml", answerable=9))
    with pytest.raises(UsageError, match="10 answerable and 4"):
        ab_llm.load_golden(_golden(tmp_path / "g.yaml", unanswerable=4))


def test_exit2_prompt_without_refusal(monkeypatch: pytest.MonkeyPatch, run) -> None:
    """Without D-26 the harness refuses to run."""
    monkeypatch.setattr(ab_llm, "SYSTEM_PROMPT", "No refusal sentence here.")
    folder, golden = run
    with pytest.raises(UsageError, match="D-26"):
        ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)


def test_exit2_golden_changed(run) -> None:
    """A golden edit after freeze is refused."""
    folder, golden = run
    golden.write_text(golden.read_text() + "\n# edited\n")
    with pytest.raises(UsageError, match="changed after freeze"):
        ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)


def test_exit2_answers_exist(run) -> None:
    """An old answers.jsonl is never appended to."""
    folder, golden = run
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)
    with pytest.raises(UsageError, match="already holds answers"):
        ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)


@pytest.mark.parametrize("value, message", [("", "empty supported"), ("maybe", "not y or n")])
def test_exit2_bad_judgement(run, tmp_path: Path, value: str, message: str) -> None:
    """Empty or invalid judgements stop the score."""
    folder, golden = run
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)
    with (folder / "judge.csv").open() as fh:
        sheet = list(csv.DictReader(fh))
    for row in sheet:
        row["supported"] = "y"
    sheet[0]["supported"] = value
    with (folder / "judge.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(sheet[0]))
        writer.writeheader()
        writer.writerows(sheet)
    with pytest.raises(UsageError, match=message):
        ab_llm.score(folder, experiments_path=tmp_path / "e.jsonl")


def test_exit2_key_missing(run, tmp_path: Path) -> None:
    """Score needs key.json."""
    folder, golden = run
    ab_llm.generate(folder, ["m-inc", "m-ch"], client=_client(FakeOllama()), golden_path=golden)
    (folder / "key.json").unlink()
    with pytest.raises(UsageError, match="key.json"):
        ab_llm.score(folder, experiments_path=tmp_path / "e.jsonl")


def test_main_maps_errors_to_exit_codes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """UsageError exits 2; FatalError exits 1."""
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setattr(ab_llm, "load_dotenv", lambda: None)
    assert ab_llm.main(["generate", "--run", str(tmp_path), "--models", "a"]) == 2

    def no_url(*args, **kwargs):
        raise ab_llm.FatalError("OLLAMA_URL is not set")

    monkeypatch.setattr(ab_llm, "generate", no_url)
    assert ab_llm.main(["generate", "--run", str(tmp_path)]) == 1
