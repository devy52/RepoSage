"""Dense Vector Retrieval Module.

Purpose:
    Executes first-stage dense vector search against pgvector with SQL-level ACL filtering,
    returning candidates ordered by cosine similarity.

Architecture Fit:
    Located in `retrieval/dense.py`. Serves as Baseline Config A and the dense component
    in hybrid fusion (Configs B–E).
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from db.models import Chunk
from ingest.embed import EmbedderClient
from retrieval.acl import (
    RetrievalFilter,
    apply_retrieval_filters,
    assert_chunks_within_acl,
    validate_allowed_acls,
)

DEFAULT_DENSE_TOP_K: int = 50

type DenseSelect = Select[uuid.UUID, uuid.UUID, str, str, dict[str, Any], Any]


@dataclass
class RetrievedChunk:
    """Represents a passage returned by retrieval with relevance score."""

    chunk_id: str
    document_id: str
    content: str
    score: float
    acl_level: str
    heading_path: str = ""
    url: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


class DenseRetriever:
    """Executes dense vector similarity search over pgvector with SQL-level ACL filtering."""

    def __init__(
        self,
        db_session: Session,
        embedder: EmbedderClient | None = None,
        default_top_k: int = DEFAULT_DENSE_TOP_K,
    ) -> None:
        """Initialize the DenseRetriever."""
        self.db = db_session
        self.embedder = embedder or EmbedderClient()
        self.default_top_k = default_top_k

    def build_statement(
        self,
        query_vector: list[float],
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> DenseSelect:
        """Build pgvector cosine distance SQL query with mandatory ACL filtering before ranking."""
        k = top_k or self.default_top_k
        cosine_distance = Chunk.embedding.cosine_distance(query_vector)

        stmt = select(
            Chunk.id,
            Chunk.document_id,
            Chunk.content,
            Chunk.acl_level,
            Chunk.meta,
            cosine_distance.label("distance"),
        ).where(Chunk.embedding.is_not(None))

        return apply_retrieval_filters(stmt, filters).order_by("distance").limit(k)

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Perform dense vector retrieval.

        Args:
            query: User search text or question.
            filters: Security and metadata filters (including allowed ACL levels).
            top_k: Number of candidates to return.

        Returns:
            List of RetrievedChunk instances sorted by highest similarity score.
        """
        validate_allowed_acls(filters.allowed_acls)
        query_vector = self.embedder.embed_query(query)
        stmt = self.build_statement(query_vector, filters, top_k=top_k)

        # Execute query
        rows = self.db.execute(stmt).all()

        retrieved: list[RetrievedChunk] = []
        for row in rows:
            chunk_id = str(row[0])
            doc_id = str(row[1])
            content = str(row[2])
            acl_level = str(row[3])
            meta = row[4] if isinstance(row[4], dict) else {}
            distance = float(row[5]) if row[5] is not None else 1.0

            # Convert distance in [0, 2] to similarity score
            score = 1.0 - distance

            retrieved.append(
                RetrievedChunk(
                    chunk_id=chunk_id,
                    document_id=doc_id,
                    content=content,
                    score=score,
                    acl_level=acl_level,
                    heading_path=meta.get("heading_path", ""),
                    url=meta.get("url", ""),
                    meta=meta,
                )
            )

        assert_chunks_within_acl(retrieved, filters)
        return retrieved
