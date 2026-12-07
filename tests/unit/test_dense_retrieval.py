"""Unit tests for DenseRetriever.

Verifies SQL filter construction, vector search parameterization, and output transformation.
"""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from retrieval.acl import ACLViolationError, RetrievalFilter
from retrieval.dense import DenseRetriever


def test_dense_retriever_query():
    """Verify DenseRetriever generates query embedding and executes filtered query."""
    mock_db = MagicMock()
    mock_embedder = MagicMock()
    mock_embedder.embed_query.return_value = [0.1] * 384

    # Simulate database rows returned: (id, doc_id, content, acl_level, meta, distance)
    mock_row = (
        "chunk-123",
        "doc-456",
        "FastAPI path parameters tutorial.",
        "public",
        {"heading_path": "Tutorial > Path", "url": "https://fastapi.tiangolo.com/tutorial/"},
        0.15,  # distance
    )
    mock_db.execute.return_value.all.return_value = [mock_row]

    retriever = DenseRetriever(db_session=mock_db, embedder=mock_embedder)
    filters = RetrievalFilter(allowed_acls=["public"])

    results = retriever.search(query="How to use path params?", filters=filters, top_k=5)

    mock_embedder.embed_query.assert_called_once_with("How to use path params?")
    assert mock_db.execute.called

    assert len(results) == 1
    assert results[0].chunk_id == "chunk-123"
    assert results[0].document_id == "doc-456"
    assert results[0].score == 0.85  # 1.0 - 0.15
    assert results[0].heading_path == "Tutorial > Path"
    assert results[0].url == "https://fastapi.tiangolo.com/tutorial/"


def test_dense_retriever_sql_places_acl_before_ranking():
    """Verify dense SQL enforces chunk (and doc) ACL filters before ORDER BY / LIMIT."""
    mock_db = MagicMock()
    mock_embedder = MagicMock()
    retriever = DenseRetriever(db_session=mock_db, embedder=mock_embedder)

    filters = RetrievalFilter(allowed_acls=["public"], source_types=["docs"])
    stmt = retriever.build_statement([0.1] * 384, filters=filters, top_k=10)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql_str = str(compiled)

    assert "chunks.embedding IS NOT NULL" in sql_str
    assert "chunks.acl_level IN" in sql_str
    assert "documents.acl_level IN" in sql_str
    assert sql_str.index("chunks.acl_level IN") < sql_str.index("ORDER BY")
    assert sql_str.index("ORDER BY") < sql_str.index("LIMIT")
    assert ["public"] in compiled.params.values()


def test_dense_retriever_fails_closed_on_invalid_or_leaked_acl():
    """Verify DenseRetriever rejects empty/unknown ACLs before embedding and blocks leaked rows."""
    mock_db = MagicMock()
    mock_embedder = MagicMock()
    retriever = DenseRetriever(db_session=mock_db, embedder=mock_embedder)

    with pytest.raises(ValueError, match="allowed_acls must not be empty"):
        retriever.search("query", filters=RetrievalFilter(allowed_acls=[]))
    mock_embedder.embed_query.assert_not_called()

    with pytest.raises(ValueError, match="Unrecognized ACL level"):
        retriever.search("query", filters=RetrievalFilter(allowed_acls=["secret"]))
    mock_embedder.embed_query.assert_not_called()

    # Simulate DB mistakenly returning a maintainer chunk under community filter
    mock_embedder.embed_query.return_value = [0.1] * 384
    mock_db.execute.return_value.all.return_value = [
        ("chunk-leak", "doc-leak", "Confidential note", "maintainer", {}, 0.05)
    ]
    with pytest.raises(ACLViolationError, match="chunk-leak"):
        retriever.search("query", filters=RetrievalFilter(allowed_acls=["public"]))
