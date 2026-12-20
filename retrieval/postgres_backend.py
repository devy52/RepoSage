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
import re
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
_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_LEXICAL_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "access",
        "an",
        "and",
        "are",
        "as",
        "at",
        "automatically",
        "be",
        "built",
        "by",
        "can",
        "configure",
        "create",
        "declare",
        "define",
        "directly",
        "do",
        "does",
        "during",
        "each",
        "enforce",
        "extra",
        "fastapi",
        "for",
        "from",
        "get",
        "handle",
        "how",
        "i",
        "in",
        "inside",
        "into",
        "is",
        "it",
        "its",
        "like",
        "make",
        "my",
        "native",
        "of",
        "on",
        "or",
        "other",
        "pass",
        "passing",
        "per",
        "provide",
        "provides",
        "return",
        "returning",
        "saying",
        "set",
        "should",
        "that",
        "the",
        "their",
        "this",
        "to",
        "trigger",
        "use",
        "using",
        "via",
        "what",
        "when",
        "where",
        "which",
        "why",
        "with",
        "without",
        "work",
        "works",
        "write",
        "you",
        "your",
    }
)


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


def _extract_distinctive_tokens(text: str) -> list[str]:
    """Extract distinctive lowercase query tokens without diluting length by compound splitting."""
    raw_tokens = _TOKEN_RE.findall(text.lower())
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in raw_tokens:
        if len(tok) <= 1 or tok in _LEXICAL_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        ordered.append(tok)
    return ordered


def _doc_token_match_weight(query_tok: str, doc_tokens: set[str]) -> float:
    """Score query-token match in doc_tokens (exact=1.0, stem=0.75, sub-part=0.85)."""
    if query_tok in doc_tokens:
        return 1.0
    if "_" in query_tok:
        parts = [p for p in query_tok.split("_") if len(p) >= 2 and p not in _LEXICAL_STOPWORDS]
        if parts and all(p in doc_tokens for p in parts):
            return 0.85
    if len(query_tok) >= 4:
        stem = query_tok[:4]
        if any(dt.startswith(stem) for dt in doc_tokens):
            return 0.75
    return 0.0


def score_lexical_relevance(query: str, docs: list[str]) -> list[float]:
    """Score (query, doc) relevance in [0, 1] using distinctive term and heading overlap.

    Replaces rank-only score constants so `SufficiencyChecker` receives genuine
    relevance signal when the cross-encoder neural model is disabled.
    """
    if not docs:
        return []

    query_tokens = _extract_distinctive_tokens(query)
    if not query_tokens:
        return [0.0 for _ in docs]

    # Identify technical/identifier tokens (CamelCase, snake_case, digits, acronyms)
    raw_surface = re.findall(r"[A-Za-z0-9_]+", query)
    tech_tokens = {
        tok.lower()
        for tok in raw_surface
        if tok.lower() not in _LEXICAL_STOPWORDS
        and (
            "_" in tok
            or any(c.isdigit() for c in tok)
            or any(c.isupper() for c in tok[1:])
            or (tok.isupper() and len(tok) >= 2)
        )
    }

    scores: list[float] = []
    for idx, doc in enumerate(docs):
        doc_tokens = set(_TOKEN_RE.findall(_CAMEL_SPLIT_RE.sub(" ", doc).replace("_", " ").lower()))
        doc_tokens.update(_TOKEN_RE.findall(doc.lower()))

        first_line = next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")
        heading_tokens = set(
            _TOKEN_RE.findall(_CAMEL_SPLIT_RE.sub(" ", first_line).replace("_", " ").lower())
        )
        heading_tokens.update(_TOKEN_RE.findall(first_line.lower()))

        matched_sum = sum(_doc_token_match_weight(qt, doc_tokens) for qt in query_tokens)
        term_cov = matched_sum / len(query_tokens)

        heading_hits = sum(_doc_token_match_weight(qt, heading_tokens) for qt in query_tokens)
        heading_cov = heading_hits / len(query_tokens)

        tech_bonus = 0.0
        if tech_tokens:
            tech_hits = sum(_doc_token_match_weight(tt, doc_tokens) for tt in tech_tokens)
            tech_bonus = 0.14 * (tech_hits / len(tech_tokens))

        # Small rank prior preserves hybrid RRF tie-breaking without inflating off-topic docs.
        rank_prior = 0.08 / (1.0 + idx)
        raw_score = (0.78 * term_cov) + (0.20 * heading_cov) + tech_bonus + rank_prior
        scores.append(round(min(1.0, max(0.0, raw_score)), 6))

    return scores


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
            else CrossEncoderReranker(scorer_fn=score_lexical_relevance)
        )

    return RetrievalPipeline(
        dense_retriever=dense_backend,
        sparse_retriever=sparse_backend,
        reranker=active_reranker,
    )
