"""Unit tests for Reciprocal Rank Fusion (RRF) and HybridRetriever.

Verifies exact hand-computed RRF scores, immutability of inputs, limit truncation,
and hybrid fusion across dense and sparse backends.
"""

import pytest

from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.fusion import HybridRetriever, reciprocal_rank_fusion


def _make_chunk(cid: str, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid,
        document_id=f"doc-{cid}",
        content=f"Content for {cid}",
        score=score,
        acl_level="public",
    )


def test_rrf_matches_hand_computed_scores():
    """Verify RRF scores match exact hand-computed 1/(k + rank) values."""
    a_dense = _make_chunk("A", score=0.95)
    b_dense = _make_chunk("B", score=0.80)
    c_dense = _make_chunk("C", score=0.70)

    b_sparse = _make_chunk("B", score=12.0)
    d_sparse = _make_chunk("D", score=8.0)
    a_sparse = _make_chunk("A", score=5.0)

    fused = reciprocal_rank_fusion(
        [[a_dense, b_dense, c_dense], [b_sparse, d_sparse, a_sparse]],
        rrf_k=60,
        limit=None,
    )

    assert [c.chunk_id for c in fused] == ["B", "A", "D", "C"]

    expected_scores = {
        "B": (1.0 / 62) + (1.0 / 61),
        "A": (1.0 / 61) + (1.0 / 63),
        "D": 1.0 / 62,
        "C": 1.0 / 63,
    }
    for chunk in fused:
        assert chunk.score == pytest.approx(expected_scores[chunk.chunk_id])

    # Input chunk scores must not be mutated
    assert a_dense.score == 0.95
    assert b_sparse.score == 12.0


def test_rrf_limit_and_empty_inputs():
    """Verify limit truncation, empty ranked lists, and invalid rrf_k guard."""
    chunks = [_make_chunk("X"), _make_chunk("Y"), _make_chunk("Z")]
    limited = reciprocal_rank_fusion([chunks], rrf_k=60, limit=2)
    assert [c.chunk_id for c in limited] == ["X", "Y"]

    assert reciprocal_rank_fusion([]) == []

    with pytest.raises(ValueError, match="rrf_k must be non-negative"):
        reciprocal_rank_fusion([chunks], rrf_k=-1)


class _StubBackend:
    """Stub retrieval backend capturing passed filter and returning preset chunks."""

    def __init__(self, results: list[RetrievedChunk]) -> None:
        self.results = results
        self.last_filter: RetrievalFilter | None = None

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        self.last_filter = filters
        return self.results[: top_k or len(self.results)]


def test_hybrid_retriever_fuses_dense_and_sparse():
    """Verify HybridRetriever forwards filters and elevates shared candidates via RRF."""
    dense_backend = _StubBackend([_make_chunk("doc-1"), _make_chunk("shared")])
    sparse_backend = _StubBackend([_make_chunk("issue-1"), _make_chunk("shared")])

    hybrid = HybridRetriever(
        dense_retriever=dense_backend,
        sparse_retriever=sparse_backend,
        rrf_k=60,
        candidate_limit=10,
    )
    filters = RetrievalFilter(allowed_acls=["public"], source_types=["doc", "issue"])
    results = hybrid.search("response_model validation error", filters=filters)

    assert dense_backend.last_filter == filters
    assert sparse_backend.last_filter == filters
    # "shared" appears at rank 2 in both lists -> 2 * (1/62) > single rank-1 (1/61)
    assert results[0].chunk_id == "shared"
    assert len(results) == 3
