"""Unit tests for CrossEncoderReranker and RetrievalPipeline.

Verifies candidate set preservation, candidate capping, HTTP rerank with
local model fallback, error guards, and ablation configs A–C assembly.
"""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker


def _make_chunk(cid: str, score: float = 0.5, acl: str = "public") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid,
        document_id=f"doc-{cid}",
        content=f"Passage text for {cid}",
        score=score,
        acl_level=acl,
    )


def test_rerank_preserves_candidate_set_and_reorders():
    """Verify reranker reorders candidates without mutating inputs or altering ACLs."""
    c1 = _make_chunk("c1", score=0.9, acl="public")
    c2 = _make_chunk("c2", score=0.4, acl="maintainer")
    c3 = _make_chunk("c3", score=0.7, acl="public")

    reranker = CrossEncoderReranker(scorer_fn=lambda _q, _docs: [0.1, 2.5, 1.2])
    reranked = reranker.rerank("FastAPI query", [c1, c2, c3], top_n=3)

    assert [c.chunk_id for c in reranked] == ["c2", "c3", "c1"]
    assert {c.chunk_id for c in reranked}.issubset({"c1", "c2", "c3"})
    assert [c.score for c in reranked] == [2.5, 1.2, 0.1]
    assert reranked[0].acl_level == "maintainer"
    # Original objects are untouched
    assert c1.score == 0.9
    assert c2.score == 0.4


def test_rerank_respects_max_candidates_and_top_n():
    """Verify reranker caps candidate scoring at max_candidates and returns top_n."""
    candidates = [_make_chunk(f"c{i}") for i in range(35)]
    received_docs: list[str] = []

    def fake_scorer(_query: str, docs: list[str]) -> list[float]:
        received_docs.extend(docs)
        return [float(i) for i in range(len(docs))]

    reranker = CrossEncoderReranker(max_candidates=30, top_n=5, scorer_fn=fake_scorer)
    results = reranker.rerank("How to use Depends?", candidates)

    assert len(received_docs) == 30
    assert len(results) == 5
    assert [c.chunk_id for c in results] == ["c29", "c28", "c27", "c26", "c25"]


def test_rerank_http_service_and_fallback():
    """Verify HTTP /rerank usage and graceful fallback to local model on HTTP failure."""
    c1 = _make_chunk("c1")
    c2 = _make_chunk("c2")

    # 1. Successful HTTP /rerank response
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"scores": [0.2, 0.9], "count": 2}
    mock_client = MagicMock()
    mock_client.post.return_value = mock_resp

    with patch("retrieval.rerank.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value = mock_client
        reranker = CrossEncoderReranker(service_url="http://localhost:8001")
        results = reranker.rerank("query", [c1, c2])

    assert [c.chunk_id for c in results] == ["c2", "c1"]
    assert results[0].score == pytest.approx(0.9)

    # 2. HTTP ConnectError falls back to local CrossEncoder model
    with patch("retrieval.rerank.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.post.side_effect = httpx.ConnectError(
            "connection refused"
        )
        reranker = CrossEncoderReranker(service_url="http://localhost:8001")
        mock_model = MagicMock()
        mock_model.predict.return_value = [0.8, 0.1]
        reranker._model = mock_model

        fallback_results = reranker.rerank("query", [c1, c2])

    assert [c.chunk_id for c in fallback_results] == ["c1", "c2"]
    assert fallback_results[0].score == pytest.approx(0.8)


def test_rerank_empty_and_score_mismatch():
    """Verify empty candidate handling and mismatched scorer length validation."""
    c1 = _make_chunk("c1")
    reranker = CrossEncoderReranker(scorer_fn=lambda _q, _docs: [1.0, 2.0])

    assert reranker.rerank("q", []) == []
    assert reranker.rerank("q", [c1], top_n=0) == []

    with pytest.raises(ValueError, match="Reranker returned 2 scores for 1 candidates"):
        reranker.rerank("q", [c1])


class _StubBackend:
    """Deterministic stub backend returning preconfigured chunks."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        return self.chunks[: top_k or len(self.chunks)]


def test_retrieval_pipeline_configs_a_b_c():
    """Verify RetrievalPipeline behavior across configs A, B, C, and invalid config."""
    dense_backend = _StubBackend([_make_chunk("d1"), _make_chunk("d2")])
    sparse_backend = _StubBackend([_make_chunk("s1"), _make_chunk("d2")])

    # Scorer assigns higher relevance to s1 than d2 than d1
    score_map = {
        "Passage text for s1": 5.0,
        "Passage text for d2": 3.0,
        "Passage text for d1": 1.0,
    }
    reranker = CrossEncoderReranker(
        scorer_fn=lambda _q, docs: [score_map.get(d, 0.0) for d in docs]
    )

    pipeline = RetrievalPipeline(
        dense_retriever=dense_backend,
        sparse_retriever=sparse_backend,
        reranker=reranker,
        final_top_k=2,
    )
    filters = RetrievalFilter(allowed_acls=["public"])

    res_a = pipeline.retrieve("q", filters=filters, config="A")
    assert res_a.reranked is False
    assert [c.chunk_id for c in res_a.chunks] == ["d1", "d2"]

    res_b = pipeline.retrieve("q", filters=filters, config="B")
    assert res_b.reranked is False
    assert res_b.chunks[0].chunk_id == "d2"
    assert len(res_b.chunks) == 2

    res_c = pipeline.retrieve("q", filters=filters, config="C")
    assert res_c.reranked is True
    assert res_c.candidate_count == 3
    assert [c.chunk_id for c in res_c.chunks] == ["s1", "d2"]

    with pytest.raises(ValueError, match="Invalid retrieval config"):
        pipeline.retrieve("q", filters=filters, config="Z")
