"""Unit tests for Sparse FTS / BM25 Retrieval and SQL ACL Filters.

Verifies SQL statement generation, row mapping, fail-closed ACL enforcement,
and in-memory BM25 pre-filtering before ranking.
"""

from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from db.models import Chunk
from retrieval.acl import ACLViolationError, RetrievalFilter, apply_retrieval_filters
from retrieval.dense import RetrievedChunk
from retrieval.sparse import InMemoryBM25Retriever, SparseRetriever


def test_sparse_retriever_sql_includes_acl_and_metadata_filters():
    """Verify compiled Postgres SQL includes websearch_to_tsquery, ts_rank_cd, ACLs, and filters."""
    mock_db = MagicMock()
    retriever = SparseRetriever(db_session=mock_db)
    filters = RetrievalFilter(
        allowed_acls=["public"],
        source_types=["issue"],
        metadata_filters={"state": "closed"},
    )

    stmt = retriever.build_statement("FastAPI Depends validation", filters=filters, top_k=15)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql_str = str(compiled)
    param_values = list(compiled.params.values())

    assert "websearch_to_tsquery" in sql_str
    assert "ts_rank_cd" in sql_str
    assert "chunks.acl_level IN" in sql_str
    assert "documents.acl_level IN" in sql_str
    assert "documents.source_type IN" in sql_str
    assert sql_str.index("chunks.acl_level IN") < sql_str.index("ORDER BY")
    assert sql_str.index("ORDER BY") < sql_str.index("LIMIT")
    assert ["public"] in param_values
    assert ["issue"] in param_values
    assert "state" in param_values
    assert "closed" in param_values


def test_sparse_retriever_search_maps_rows_and_handles_empty_query():
    """Verify blank query returns [] and mocked DB row maps to RetrievedChunk."""
    mock_db = MagicMock()
    retriever = SparseRetriever(db_session=mock_db)
    filters = RetrievalFilter(allowed_acls=["public"])

    # Blank query short-circuits without hitting DB
    assert retriever.search("   ", filters=filters) == []
    mock_db.execute.assert_not_called()

    mock_row = (
        "chunk-sparse-1",
        "doc-sparse-1",
        "Use Depends() for dependency injection.",
        "public",
        {
            "heading_path": "Tutorial > Dependencies",
            "url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
        },
        0.42,
    )
    mock_db.execute.return_value.all.return_value = [mock_row]

    results = retriever.search("Depends", filters=filters, top_k=5)
    assert mock_db.execute.called
    assert len(results) == 1
    assert results[0].chunk_id == "chunk-sparse-1"
    assert results[0].score == pytest.approx(0.42)
    assert results[0].heading_path == "Tutorial > Dependencies"
    assert results[0].url == "https://fastapi.tiangolo.com/tutorial/dependencies/"


def test_in_memory_bm25_enforces_acl_before_ranking():
    """Verify community queries never receive maintainer chunks even on exact keyword match."""
    chunks = [
        RetrievedChunk(
            chunk_id="maint-1",
            document_id="doc-m",
            content="Secret internal triage note for CVE-9999 token leak patch.",
            score=0.0,
            acl_level="maintainer",
            meta={"source_type": "triage_note"},
        ),
        RetrievedChunk(
            chunk_id="pub-1",
            document_id="doc-p1",
            content="FastAPI security token OAuth2 documentation guide.",
            score=0.0,
            acl_level="public",
            meta={"source_type": "doc"},
        ),
        RetrievedChunk(
            chunk_id="pub-2",
            document_id="doc-p2",
            content="Path parameters tutorial.",
            score=0.0,
            acl_level="public",
            meta={"source_type": "doc"},
        ),
        RetrievedChunk(
            chunk_id="pub-3",
            document_id="doc-p3",
            content="Response model validation tutorial.",
            score=0.0,
            acl_level="public",
            meta={"source_type": "doc"},
        ),
    ]

    bm25 = InMemoryBM25Retriever(chunks)

    comm_results = bm25.search(
        "internal triage note CVE-9999 token leak",
        filters=RetrievalFilter(allowed_acls=["public"]),
    )
    assert all(c.acl_level == "public" for c in comm_results)
    assert "maint-1" not in [c.chunk_id for c in comm_results]
    assert comm_results[0].chunk_id == "pub-1"

    maint_results = bm25.search(
        "internal triage note CVE-9999 token leak",
        filters=RetrievalFilter(allowed_acls=["public", "maintainer"]),
    )
    assert maint_results[0].chunk_id == "maint-1"


def test_apply_retrieval_filters_empty_acls_fails_closed():
    """Verify empty allowed_acls raises ValueError instead of returning unfiltered rows."""
    stmt = select(Chunk.id)
    with pytest.raises(ValueError, match="allowed_acls must not be empty"):
        apply_retrieval_filters(stmt, RetrievalFilter(allowed_acls=[]))


def test_sparse_and_bm25_fail_closed_and_block_leaked_rows():
    """Verify sparse SQL and in-memory BM25 reject invalid ACLs and block leaked maintainer rows."""
    mock_db = MagicMock()
    retriever = SparseRetriever(db_session=mock_db)

    with pytest.raises(ValueError, match="allowed_acls must not be empty"):
        retriever.search("   ", filters=RetrievalFilter(allowed_acls=[]))

    mock_db.execute.return_value.all.return_value = [
        ("chunk-maint-leak", "doc-m", "Internal triage secret", "maintainer", {}, 0.9)
    ]
    with pytest.raises(ACLViolationError, match="chunk-maint-leak"):
        retriever.search("triage", filters=RetrievalFilter(allowed_acls=["public"]))

    bm25 = InMemoryBM25Retriever([])
    with pytest.raises(ValueError, match="Unrecognized ACL level"):
        bm25.search("Depends", filters=RetrievalFilter(allowed_acls=["internal_only"]))
