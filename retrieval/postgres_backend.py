"""Session-Scoped Postgres Retrieval Backend Module.

Purpose:
    Wraps `DenseRetriever` and `SparseRetriever` in stateless, per-call SQLAlchemy
    session scopes so FastAPI handlers and `RetrievalPipeline` can query live
    Postgres+pgvector without holding open connections or importing `db`/`sqlalchemy`
    inside the `api/` layer.

Architecture Fit:
    Located in `retrieval/postgres_backend.py`. Consumed by `api/deps.py` to keep
    `api -> retrieval -> db` layering intact (`scripts/check_imports.py`).
"""

import os
from collections.abc import Callable

from sqlalchemy.orm import Session

from db.models import Chunk
from db.session import SessionLocal
from ingest.embed import EmbedderClient
from retrieval.acl import RetrievalFilter
from retrieval.dense import DenseRetriever, RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker
from retrieval.sparse import SparseRetriever

DEFAULT_RERANK_BASE_SCORE: float = 0.94
DEFAULT_RERANK_STEP_DECAY: float = 0.04
DEFAULT_RERANK_FLOOR_SCORE: float = 0.65


class SessionScopedDenseRetriever:
    """Thread-safe SearchBackend opening a fresh DB session per dense query."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        embedder: EmbedderClient | None = None,
    ) -> None:
        """Initialize the dense backend with reusable embedder and session factory."""
        self._session_factory = session_factory
        self._embedder = embedder or EmbedderClient()

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Run pgvector dense retrieval within an isolated session."""
        db = self._session_factory()
        try:
            return DenseRetriever(db, embedder=self._embedder).search(
                query, filters=filters, top_k=top_k
            )
        finally:
            db.close()


class SessionScopedSparseRetriever:
    """Thread-safe SearchBackend opening a fresh DB session per Postgres FTS query."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal) -> None:
        """Initialize the sparse FTS backend with a session factory."""
        self._session_factory = session_factory

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Run Postgres FTS retrieval within an isolated session."""
        db = self._session_factory()
        try:
            return SparseRetriever(db).search(query, filters=filters, top_k=top_k)
        finally:
            db.close()


def postgres_has_indexed_chunks(
    session_factory: Callable[[], Session] = SessionLocal,
) -> bool:
    """Return True when Postgres is reachable and holds at least one embedded chunk."""
    db: Session | None = None
    try:
        db = session_factory()
        row = db.query(Chunk.id).filter(Chunk.embedding.is_not(None)).limit(1).first()
        return row is not None
    except Exception:
        return False
    finally:
        if db is not None:
            db.close()


def _preserve_rrf_rank_scores(_query: str, docs: list[str]) -> list[float]:
    """Assign deterministic calibrated scores preserving hybrid RRF ordering."""
    return [
        max(
            DEFAULT_RERANK_FLOOR_SCORE,
            DEFAULT_RERANK_BASE_SCORE - DEFAULT_RERANK_STEP_DECAY * idx,
        )
        for idx, _ in enumerate(docs)
    ]


def build_postgres_pipeline(
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    embedder: EmbedderClient | None = None,
    reranker: CrossEncoderReranker | None = None,
) -> RetrievalPipeline:
    """Construct a hybrid `RetrievalPipeline` backed by live Postgres+pgvector."""
    dense_backend = SessionScopedDenseRetriever(
        session_factory=session_factory,
        embedder=embedder,
    )
    sparse_backend = SessionScopedSparseRetriever(session_factory=session_factory)

    active_reranker = reranker
    if active_reranker is None:
        use_cross_encoder = os.getenv("REPOSAGE_ENABLE_CROSS_ENCODER", "false").lower().strip() in (
            "1",
            "true",
            "yes",
        )
        active_reranker = (
            CrossEncoderReranker()
            if use_cross_encoder
            else CrossEncoderReranker(scorer_fn=_preserve_rrf_rank_scores)
        )

    return RetrievalPipeline(
        dense_retriever=dense_backend,
        sparse_retriever=sparse_backend,
        reranker=active_reranker,
    )
