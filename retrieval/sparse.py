"""Sparse Full-Text & BM25 Retrieval Module.

Purpose:
    Executes sparse keyword retrieval via PostgreSQL full-text search
    (`websearch_to_tsquery` + `ts_rank_cd`) with mandatory SQL-level ACL and
    metadata filtering, alongside an in-memory BM25Okapi retriever for offline
    testing and evaluation.

Inputs:
    Query string, RetrievalFilter (allowed ACLs, source types, metadata), top_k.

Outputs:
    Ranked lists of RetrievedChunk instances ordered by descending relevance score.

Architecture Fit:
    Located in `retrieval/sparse.py`. Paired with `retrieval/dense.py` and fused
    in `retrieval/fusion.py` (Config B+).
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from rank_bm25 import BM25Okapi
from sqlalchemy import Select, desc, func, select
from sqlalchemy.orm import Session

from db.models import Chunk
from retrieval.acl import (
    RetrievalFilter,
    apply_retrieval_filters,
    assert_chunks_within_acl,
    validate_allowed_acls,
)
from retrieval.dense import RetrievedChunk

DEFAULT_SPARSE_TOP_K: int = 50
DEFAULT_TS_CONFIG: str = "english"
DEFAULT_NORMALIZATION_RANK: int = 32

type SparseSelect = Select[uuid.UUID, uuid.UUID, str, str, dict[str, Any], Any]

_TOKEN_PATTERN = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase alphanumeric terms for BM25 scoring."""
    return _TOKEN_PATTERN.findall(text.lower())


class SparseRetriever:
    """Executes PostgreSQL FTS search over chunk tsvectors with SQL-level ACLs."""

    def __init__(
        self,
        db_session: Session,
        default_top_k: int = DEFAULT_SPARSE_TOP_K,
        ts_config: str = DEFAULT_TS_CONFIG,
        normalization_rank: int = DEFAULT_NORMALIZATION_RANK,
    ) -> None:
        """Initialize the SparseRetriever."""
        self.db = db_session
        self.default_top_k = default_top_k
        self.ts_config = ts_config
        self.normalization_rank = normalization_rank

    def build_statement(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> SparseSelect:
        """Build the PostgreSQL FTS query with ACL and metadata filters before ranking."""
        k = top_k or self.default_top_k
        ts_query = func.websearch_to_tsquery(self.ts_config, query)
        rank_score = func.ts_rank_cd(Chunk.tsv, ts_query, self.normalization_rank)

        stmt = select(
            Chunk.id,
            Chunk.document_id,
            Chunk.content,
            Chunk.acl_level,
            Chunk.meta,
            rank_score.label("rank_score"),
        ).where(Chunk.tsv.op("@@")(ts_query))

        stmt = apply_retrieval_filters(stmt, filters)
        return stmt.order_by(desc("rank_score")).limit(k)

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Execute full-text search and return ranked RetrievedChunk instances."""
        validate_allowed_acls(filters.allowed_acls)
        if not query.strip():
            return []

        stmt = self.build_statement(query, filters, top_k=top_k)
        rows = self.db.execute(stmt).all()

        retrieved: list[RetrievedChunk] = []
        for row in rows:
            meta = row[4] if isinstance(row[4], dict) else {}
            score = float(row[5]) if row[5] is not None else 0.0
            retrieved.append(
                RetrievedChunk(
                    chunk_id=str(row[0]),
                    document_id=str(row[1]),
                    content=str(row[2]),
                    score=score,
                    acl_level=str(row[3]),
                    heading_path=meta.get("heading_path", ""),
                    url=meta.get("url", ""),
                    meta=meta,
                )
            )

        assert_chunks_within_acl(retrieved, filters)
        return retrieved


class InMemoryBM25Retriever:
    """In-memory BM25Okapi sparse retriever enforcing ACL filters before ranking."""

    def __init__(
        self,
        chunks: Sequence[RetrievedChunk],
        default_top_k: int = DEFAULT_SPARSE_TOP_K,
    ) -> None:
        """Initialize the in-memory BM25 retriever with a sequence of chunks."""
        self.chunks = list(chunks)
        self.default_top_k = default_top_k

    def _is_eligible(
        self,
        chunk: RetrievedChunk,
        filters: RetrievalFilter,
        allowed_acls: set[str],
    ) -> bool:
        """Check whether a chunk passes ACL, source_type, and metadata constraints."""
        if chunk.acl_level.strip().lower() not in allowed_acls:
            return False

        if filters.source_types:
            source_type = chunk.meta.get("source_type")
            if source_type not in filters.source_types:
                return False

        if filters.metadata_filters:
            for key, value in filters.metadata_filters.items():
                if str(chunk.meta.get(key)) != str(value):
                    return False

        return True

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Score eligible chunks with BM25Okapi after ACL and metadata pre-filtering."""
        allowed = set(validate_allowed_acls(filters.allowed_acls))

        if not query.strip():
            return []

        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        eligible = [c for c in self.chunks if self._is_eligible(c, filters, allowed)]
        if not eligible:
            return []

        tokenized_corpus = [_tokenize(c.content) for c in eligible]
        bm25 = BM25Okapi(tokenized_corpus)
        scores = bm25.get_scores(query_tokens)

        scored_pairs = [
            (chunk, float(score))
            for chunk, score in zip(eligible, scores, strict=True)
            if float(score) > 0.0
        ]
        scored_pairs.sort(key=lambda pair: (-pair[1], pair[0].chunk_id))

        k = top_k or self.default_top_k
        return [replace(chunk, score=score) for chunk, score in scored_pairs[:k]]
