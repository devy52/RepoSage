"""Models HTTP Service.

Purpose:
    Exposes embedding and cross-encoder reranking over HTTP to isolate ML models
    and PyTorch runtimes from the primary API server.

Architecture Fit:
    Located in `models_service/main.py`. Runs as a standalone service in Docker Compose
    (`models: embedder+reranker service`).
"""

import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="RepoSage Models Service", version="0.1.0")

# Model configuration constants
DEFAULT_EMBED_MODEL: str = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
DEFAULT_RERANK_MODEL: str = os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")

_embedder_model = None
_reranker_model = None


def get_embedder():
    """Lazily load the SentenceTransformer embedder."""
    global _embedder_model
    if _embedder_model is None:
        from sentence_transformers import SentenceTransformer

        _embedder_model = SentenceTransformer(DEFAULT_EMBED_MODEL, device="cpu")
    return _embedder_model


def get_reranker():
    """Lazily load the CrossEncoder reranker."""
    global _reranker_model
    if _reranker_model is None:
        from sentence_transformers import CrossEncoder

        _reranker_model = CrossEncoder(DEFAULT_RERANK_MODEL, device="cpu")
    return _reranker_model


class EmbedRequest(BaseModel):
    """Request payload for text embedding."""

    texts: list[str] = Field(..., min_length=1, description="List of text chunks to embed.")


class EmbedResponse(BaseModel):
    """Response payload containing generated vectors."""

    embeddings: list[list[float]]
    dimensions: int
    count: int


class RerankRequest(BaseModel):
    """Request payload for cross-encoder reranking."""

    query: str = Field(..., description="The user query.")
    documents: list[str] = Field(
        ..., min_length=1, description="List of retrieved documents to score."
    )


class RerankResponse(BaseModel):
    """Response payload containing relevance scores."""

    scores: list[float]
    count: int


class HealthResponse(BaseModel):
    """Liveness and model status response."""

    status: str
    embedder: str
    reranker: str


@app.get("/healthz", response_model=HealthResponse)
def health_check():
    """Liveness probe."""
    return HealthResponse(
        status="ok",
        embedder=DEFAULT_EMBED_MODEL,
        reranker=DEFAULT_RERANK_MODEL,
    )


@app.post("/embed", response_model=EmbedResponse)
def embed(request: EmbedRequest):
    """Compute dense embeddings for input texts."""
    try:
        model = get_embedder()
        embeddings = model.encode(
            request.texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        vector_list = [emb.tolist() for emb in embeddings]
        dims = len(vector_list[0]) if vector_list else 0
        return EmbedResponse(embeddings=vector_list, dimensions=dims, count=len(vector_list))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Embedding generation failed: {e}") from e


@app.post("/rerank", response_model=RerankResponse)
def rerank(request: RerankRequest):
    """Score query-document pairs using cross-encoder."""
    try:
        model = get_reranker()
        pairs = [[request.query, doc] for doc in request.documents]
        scores = model.predict(pairs)
        score_list = [float(s) for s in scores]
        return RerankResponse(scores=score_list, count=len(score_list))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Reranking failed: {e}") from e
