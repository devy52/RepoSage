"""Unit tests for Models Service HTTP endpoints.

Verifies /healthz, /embed, and /rerank endpoints using FastAPI TestClient.
"""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from models_service.main import app

client = TestClient(app)


def test_healthz_endpoint():
    """Verify /healthz returns ok status and model names."""
    response = client.get("/healthz")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "bge-small-en-v1.5" in data["embedder"]
    assert "ms-marco-MiniLM-L-6-v2" in data["reranker"]


@patch("models_service.main.get_embedder")
def test_embed_endpoint(mock_get_embedder):
    """Verify /embed returns expected vectors and dimensions."""
    mock_model = MagicMock()
    mock_embeddings = [MagicMock(tolist=lambda: [0.1] * 384)]
    mock_model.encode.return_value = mock_embeddings
    mock_get_embedder.return_value = mock_model

    response = client.post("/embed", json={"texts": ["Sample documentation passage."]})
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert data["dimensions"] == 384
    assert len(data["embeddings"][0]) == 384


@patch("models_service.main.get_reranker")
def test_rerank_endpoint(mock_get_reranker):
    """Verify /rerank returns cross-encoder score list."""
    mock_model = MagicMock()
    mock_model.predict.return_value = [2.45, -1.2]
    mock_get_reranker.return_value = mock_model

    response = client.post(
        "/rerank",
        json={
            "query": "What is a Path parameter?",
            "documents": ["Path parameters are part of the path.", "Query parameters follow ?."],
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 2
    assert data["scores"] == [2.45, -1.2]
