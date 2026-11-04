"""
test_query.py — Tests for the not-found decision in the query pipeline.

Every stage is replaced by a fake, so no model or database runs.
"""

from __future__ import annotations

import pytest

from akita import query
from akita.generation import Answer
from akita.query import QueryConfig, answer_question
from akita.reranking import RerankedCandidate


@pytest.fixture
def stages(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Fake stages. Set state['score'] for the best rerank score."""
    state = {"score": 0.0, "generate_calls": []}

    def fake_rerank(question, fused, limit):
        return [RerankedCandidate("c:1", "t", state["score"], 1, 1)]

    def fake_generate(question, contexts, num_ctx):
        state["generate_calls"].append(num_ctx)
        return Answer(text="answer [1]", contexts=(), question=question)

    monkeypatch.setattr(query, "embed_query", lambda q: [0.0])
    monkeypatch.setattr(query, "search_dense", lambda *a, **k: [])
    monkeypatch.setattr(query, "search_sparse", lambda *a, **k: [])
    monkeypatch.setattr(query, "rerank", fake_rerank)
    monkeypatch.setattr(query, "assemble_context", lambda *a: ["ctx"])
    monkeypatch.setattr(query, "generate", fake_generate)
    return state


def test_weak_best_score_skips_the_model(stages: dict) -> None:
    """Below the limit, the answer is not-found and nothing is generated."""
    stages["score"] = -4.0
    answer = answer_question(None, "Q?", QueryConfig(min_rerank_score=0.0))
    assert answer.found is False
    assert stages["generate_calls"] == []


def test_strong_best_score_calls_the_model(stages: dict) -> None:
    """At or above the limit, the model runs with the configured window."""
    stages["score"] = 3.0
    answer = answer_question(None, "Q?", QueryConfig(min_rerank_score=0.0, num_ctx=12288))
    assert answer.found is True
    assert stages["generate_calls"] == [12288]


def test_no_limit_always_calls_the_model(stages: dict) -> None:
    """With the check disabled, a weak score still reaches the model."""
    stages["score"] = -9.0
    answer_question(None, "Q?", QueryConfig())
    assert len(stages["generate_calls"]) == 1
