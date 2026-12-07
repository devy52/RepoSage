"""Unit tests for EmbedderClient.

Verifies embedding dimension handling, batching, and dual-mode behavior.
"""

from unittest.mock import MagicMock

from ingest.embed import EMBEDDING_DIMENSIONS, EmbedderClient


def test_embed_texts_empty():
    """Verify embedding an empty list returns an empty list."""
    client = EmbedderClient()
    results = client.embed_texts([])
    assert results == []


def test_embed_texts_mocked_model():
    """Verify in-process embedding produces correct dimensional lists."""
    client = EmbedderClient()
    mock_model = MagicMock()
    mock_embeddings = MagicMock()
    mock_embeddings.__iter__.return_value = [
        MagicMock(tolist=lambda: [0.05] * EMBEDDING_DIMENSIONS)
    ]
    mock_model.encode.return_value = mock_embeddings
    client._model = mock_model

    result = client.embed_texts(["FastAPI dependency injection."])

    assert len(result) == 1
    assert len(result[0]) == EMBEDDING_DIMENSIONS
    assert result[0][0] == 0.05


def test_embed_query_mocked_model():
    """Verify embed_query returns a single 384-d vector."""
    client = EmbedderClient()
    mock_model = MagicMock()
    mock_embeddings = MagicMock()
    mock_embeddings.__iter__.return_value = [MagicMock(tolist=lambda: [0.1] * EMBEDDING_DIMENSIONS)]
    mock_model.encode.return_value = mock_embeddings
    client._model = mock_model

    vector = client.embed_query("How to use Depends?")

    assert len(vector) == EMBEDDING_DIMENSIONS
    assert vector[0] == 0.1
