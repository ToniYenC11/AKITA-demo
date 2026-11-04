"""
test_generation.py — Tests for citation checks and the generation request.

The model server is replaced by a fake response, so no model runs.
"""

from __future__ import annotations

import httpx
import pytest

from akita import generation
from akita.context import RetrievedContext
from akita.generation import NOT_FOUND_TEXT, generate, parse_citations
from akita.query import QueryConfig


def _context(number: int) -> RetrievedContext:
    """A passage with recognisable fields."""
    return RetrievedContext(
        chunk_id=f"doc:{number:05d}",
        text=f"Passage {number} text.",
        doc_id="doc",
        source_path="paper.pdf",
        heading_path=("2 Methods",),
        page_no=number,
        rerank_score=1.0,
        expanded=False,
    )


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Fake Ollama: records the request, returns the set reply."""
    state = {"reply": "", "request": None}

    def fake_post(url: str, json: dict, timeout: float) -> httpx.Response:
        state["request"] = {"url": url, **json}
        return httpx.Response(
            200,
            json={"message": {"content": state["reply"]}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setenv("OLLAMA_URL", "http://ollama.test/")
    monkeypatch.setenv("GENERATION_MODEL_ID", "test-model")
    monkeypatch.setattr(generation.httpx, "post", fake_post)
    return state


def test_citations_split_valid_and_invalid() -> None:
    """Numbers outside the passage range are invalid."""
    valid, invalid = parse_citations("A [1]. B [3, 2]. C [1]. D [7].", 3)
    assert valid == (1, 3, 2)
    assert invalid == (7,)


def test_bracketed_text_is_not_a_citation() -> None:
    """Only all-number brackets count."""
    assert parse_citations("See [Smith 2020] and [a].", 2) == ((), ())


def test_no_context_skips_the_model(server: dict) -> None:
    """Without passages, the server is never called."""
    answer = generate("Q?", [], num_ctx=4096)
    assert answer.text == NOT_FOUND_TEXT
    assert answer.found is False
    assert server["request"] is None


def test_request_carries_window_and_no_thinking(server: dict) -> None:
    """num_ctx and think are set, and the URL comes from the environment."""
    server["reply"] = "It works [1]."
    generate("Q?", [_context(1)], num_ctx=4096)

    request = server["request"]
    assert request["url"] == "http://ollama.test/api/chat"
    assert request["model"] == "test-model"
    assert request["options"]["num_ctx"] == 4096
    assert request["think"] is False


def test_reasoning_block_is_removed(server: dict) -> None:
    """Reasoning text and its numbers never reach the answer."""
    server["reply"] = "<think>Maybe [9] helps.</think>\nThe answer [2]."
    answer = generate("Q?", [_context(1), _context(2)], num_ctx=4096)

    assert answer.text == "The answer [2]."
    assert answer.citations == (2,)
    assert answer.invalid_citations == ()


def test_invalid_citation_is_reported(server: dict) -> None:
    """A citation to a missing passage is recorded on the answer."""
    server["reply"] = "Claim [1]. Other claim [4]."
    answer = generate("Q?", [_context(1)], num_ctx=4096)
    assert answer.invalid_citations == (4,)


def test_missing_settings_fail_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unset server URL names the variable."""
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setenv("GENERATION_MODEL_ID", "test-model")
    with pytest.raises(RuntimeError, match="OLLAMA_URL"):
        generate("Q?", [_context(1)], num_ctx=4096)


def test_window_must_hold_the_context_budget() -> None:
    """A budget larger than the window is rejected at configuration time."""
    with pytest.raises(ValueError, match="num_ctx"):
        QueryConfig(max_context_tokens=8000, num_ctx=8192)
