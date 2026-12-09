"""Unit tests for Postgres retrieval backend (`retrieval/postgres_backend.py`) and API wiring."""

from typing import Any
from unittest.mock import patch

from api.deps import _default_offline_answer, build_default_services
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.postgres_backend import (
    SessionScopedDenseRetriever,
    SessionScopedSparseRetriever,
    build_postgres_pipeline,
    postgres_has_indexed_chunks,
)


class _DummySession:
    """Minimal Session double tracking open/close lifecycle."""

    def __init__(self, row: object = None, exc: Exception | None = None) -> None:
        self.closed = False
        self._row = row
        self._exc = exc

    def query(self, *_args: Any) -> "_DummySession":
        if self._exc is not None:
            raise self._exc
        return self

    def filter(self, *_args: Any) -> "_DummySession":
        return self

    def limit(self, *_args: Any) -> "_DummySession":
        return self

    def first(self) -> object:
        return self._row

    def close(self) -> None:
        self.closed = True


def test_session_scoped_dense_and_sparse_close_sessions() -> None:
    """Session-scoped retrievers open and close a DB session on each call."""
    dense_sessions: list[_DummySession] = []
    sparse_sessions: list[_DummySession] = []

    def _dense_factory() -> Any:
        sess = _DummySession()
        dense_sessions.append(sess)
        return sess

    def _sparse_factory() -> Any:
        sess = _DummySession()
        sparse_sessions.append(sess)
        return sess

    expected = [
        RetrievedChunk(
            chunk_id="chunk-uuid-1",
            document_id="doc-uuid-1",
            content="Depends caches sub-dependencies per request.",
            score=0.88,
            acl_level="public",
            heading_path="Dependencies",
            url="https://fastapi.tiangolo.com/tutorial/dependencies/",
        )
    ]

    filters = RetrievalFilter(allowed_acls=["public"])
    with (
        patch("retrieval.postgres_backend.DenseRetriever") as dense_cls,
        patch("retrieval.postgres_backend.SparseRetriever") as sparse_cls,
    ):
        dense_cls.return_value.search.return_value = expected
        sparse_cls.return_value.search.return_value = expected

        dense_out = SessionScopedDenseRetriever(
            session_factory=_dense_factory,
            embedder=object(),  # type: ignore[arg-type]
        ).search("Depends", filters=filters, top_k=3)
        sparse_out = SessionScopedSparseRetriever(session_factory=_sparse_factory).search(
            "Depends", filters=filters, top_k=3
        )

    assert dense_out == expected
    assert sparse_out == expected
    assert len(dense_sessions) == 1 and dense_sessions[0].closed is True
    assert len(sparse_sessions) == 1 and sparse_sessions[0].closed is True


def test_postgres_has_indexed_chunks_handles_present_empty_and_errors() -> None:
    """Health check returns True when chunks exist and False cleanly on empty/error."""
    assert postgres_has_indexed_chunks(session_factory=lambda: _DummySession(row=("id-1",)))  # type: ignore[arg-type, return-value]
    assert not postgres_has_indexed_chunks(session_factory=lambda: _DummySession(row=None))  # type: ignore[arg-type, return-value]
    assert not postgres_has_indexed_chunks(
        session_factory=lambda: _DummySession(exc=RuntimeError("db down"))  # type: ignore[arg-type, return-value]
    )


def test_build_postgres_pipeline_wires_dense_sparse_and_reranker() -> None:
    """`build_postgres_pipeline` wires both DB backends and a calibrated reranker."""
    pipeline = build_postgres_pipeline(embedder=object())  # type: ignore[arg-type]
    assert isinstance(pipeline.dense_retriever, SessionScopedDenseRetriever)
    assert isinstance(pipeline.sparse_retriever, SessionScopedSparseRetriever)
    assert pipeline.reranker is not None


def test_default_offline_answer_supports_uuid_source_blocks() -> None:
    """Fallback answerer parses arbitrary `<source id="...">` blocks and refuses empty."""
    uuid_prompt = (
        '<source id="4f2d1b2c-1234-4abc-9def-0123456789ab">\n'
        "Heading: fastapi/routing.py > APIRoute\n"
        "APIRoute resolves dependencies via solve_dependencies.\n"
        "</source>\n\nQuestion: How does APIRoute resolve dependencies?"
    )
    answered = _default_offline_answer("", uuid_prompt)
    assert "[4f2d1b2c-1234-4abc-9def-0123456789ab]" in answered
    assert "solve_dependencies" in answered

    refused = _default_offline_answer("", "Question: What is X?\n\nAnswer with citations:")
    assert "do not have sufficient information" in refused


def test_build_default_services_selects_requested_retrieval_backend() -> None:
    """`build_default_services` honors explicit `offline` and `postgres` backend selection."""
    offline_services = build_default_services(retrieval_backend="offline")
    assert offline_services.retrieval_backend == "offline"

    pg_services = build_default_services(retrieval_backend="postgres")
    assert pg_services.retrieval_backend == "postgres"
