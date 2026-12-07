"""Embedding Service and Client Module.

Purpose:
    Provides text embedding generation using local BAAI/bge-small-en-v1.5 (384 dimensions).
    Supports direct in-process generation and HTTP calls to models_service with automatic
    batching and vector normalization.

Architecture Fit:
    Located in `ingest/embed.py`. Used by `ingest/cli.py` during corpus ingestion,
    and by retrieval pipeline (`retrieval/dense.py`) during query vectorization.
"""

import os

import httpx

# Configuration constants
DEFAULT_EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS: int = 384
DEFAULT_BATCH_SIZE: int = 32
DEFAULT_TIMEOUT_SECONDS: float = 30.0


class EmbedderClient:
    """Client for generating 384-dimensional dense embeddings.

    Operates in dual mode:
    1. HTTP mode: If MODELS_SERVICE_URL environment variable is set.
    2. In-process mode: Uses local sentence_transformers directly.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        service_url: str | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        """Initialize the embedder client."""
        self.model_name = model_name
        self.service_url = service_url or os.getenv("MODELS_SERVICE_URL")
        self.batch_size = batch_size
        self._model = None

    def _get_in_process_model(self):
        """Lazily load the sentence-transformers model in-process."""
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate normalized dense embeddings for a list of text strings.

        Args:
            texts: List of strings to vectorize.

        Returns:
            List of 384-dimensional float vectors.
        """
        if not texts:
            return []

        # Try HTTP service if configured
        if self.service_url:
            try:
                with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS) as client:
                    resp = client.post(
                        f"{self.service_url.rstrip('/')}/embed",
                        json={"texts": texts},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        return data["embeddings"]
            except Exception:
                # Fall back to in-process if service is unavailable
                pass

        # In-process generation
        model = self._get_in_process_model()
        embeddings = model.encode(
            texts,
            batch_size=self.batch_size,
            show_progress_bar=False,
            normalize_embeddings=True,
        )
        return [emb.tolist() for emb in embeddings]

    def embed_query(self, query: str) -> list[float]:
        """Generate normalized dense embedding for a single query string.

        bge models recommend query prefix for retrieval if specified,
        or direct normalized embedding.
        """
        # For BGE models, retrieval queries can optionally use the BGE instruction prefix
        results = self.embed_texts([query])
        return results[0]
