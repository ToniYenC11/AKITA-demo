"""
test_fusion.py — Tests for reciprocal rank fusion. Pure Python, no database.
"""

from __future__ import annotations

from akita.fusion import reciprocal_rank_fusion
from akita.retrieval import Candidate


def _ranked(source: str, *chunk_ids: str) -> list[Candidate]:
    """Build a ranked list, best first."""
    return [
        Candidate(chunk_id=cid, text=cid, score=0.0, rank=rank, source=source)
        for rank, cid in enumerate(chunk_ids, start=1)
    ]


def test_agreement_beats_a_single_top_rank() -> None:
    """A chunk found by both retrievers outranks one found by only one."""
    fused = reciprocal_rank_fusion(
        [_ranked("dense", "a", "b"), _ranked("sparse", "c", "b")]
    )
    assert fused[0].chunk_id == "b"
    assert fused[0].sources == ("dense", "sparse")


def test_empty_list_contributes_nothing() -> None:
    """A retriever that matched nothing does not change the order."""
    fused = reciprocal_rank_fusion([_ranked("dense", "a", "b"), []])
    assert [c.chunk_id for c in fused] == ["a", "b"]
    assert [c.rank for c in fused] == [1, 2]


def test_limit_applies_after_fusion() -> None:
    """The limit cuts the fused list, not the inputs."""
    fused = reciprocal_rank_fusion(
        [_ranked("dense", "a", "b", "c"), _ranked("sparse", "c")], limit=1
    )
    assert [c.chunk_id for c in fused] == ["c"]
