"""Cross-Encoder Reranking Module.

Purpose:
    Re-scores top-N first-stage retrieval candidates using a cross-encoder model
    (`cross-encoder/ms-marco-MiniLM-L-6-v2`) via the local `models_service` HTTP
    endpoint or in-process `sentence_transformers` fallback.

Inputs:
    Query string and candidate sequence of RetrievedChunk objects (capped at 30).

Outputs:
    Reordered top-k RetrievedChunk instances with updated cross-encoder scores.

Architecture Fit:
    Located in `retrieval/rerank.py`. Invoked by `retrieval/pipeline.py` for
    ablation Configs C, D, and E.
"""

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import httpx

from retrieval.dense import RetrievedChunk

logger = logging.getLogger("reposage-rerank")

DEFAULT_RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
DEFAULT_RERANK_TOP_N: int = 5
DEFAULT_RERANK_CANDIDATE_CAP: int = 30
DEFAULT_TIMEOUT_SECONDS: float = 30.0


class CrossEncoderReranker:
    """Second-stage cross-encoder scorer supporting HTTP service and in-process modes."""

    def __init__(
        self,
        model_name: str = DEFAULT_RERANKER_MODEL,
        service_url: str | None = None,
        top_n: int = DEFAULT_RERANK_TOP_N,
        max_candidates: int = DEFAULT_RERANK_CANDIDATE_CAP,
        scorer_fn: Callable[[str, list[str]], list[float]] | None = None,
    ) -> None:
        """Initialize the CrossEncoderReranker."""
        self.model_name = model_name
        self.service_url = service_url or os.getenv("MODELS_SERVICE_URL")
        self.top_n = top_n
        self.max_candidates = max_candidates
        self.scorer_fn = scorer_fn
        self._model: Any = None

    def _get_in_process_model(self) -> Any:
        """Lazily load the sentence-transformers CrossEncoder model on CPU."""
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name, device="cpu")
        return self._model

    def score_pairs(self, query: str, documents: Sequence[str]) -> list[float]:
        """Compute relevance scores for (query, document) pairs."""
        if not documents:
            return []

        doc_list = list(documents)

        if self.scorer_fn is not None:
            return [float(s) for s in self.scorer_fn(query, doc_list)]

        if self.service_url:
            try:
                with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS) as client:
                    resp = client.post(
                        f"{self.service_url.rstrip('/')}/rerank",
                        json={"query": query, "documents": doc_list},
                    )
                    if resp.status_code == 200:
                        scores = resp.json().get("scores", [])
                        if isinstance(scores, list) and len(scores) == len(doc_list):
                            return [float(s) for s in scores]
            except (httpx.HTTPError, ValueError) as err:
                logger.warning(
                    "Rerank service request failed (%s); falling back to local model.",
                    err,
                )

        model = self._get_in_process_model()
        pairs = [[query, doc] for doc in doc_list]
        raw_scores = model.predict(pairs)
        return [float(s) for s in raw_scores]

    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedChunk],
        top_n: int | None = None,
    ) -> list[RetrievedChunk]:
        """Rerank retrieved candidates and return top-N ordered by relevance."""
        limit = self.top_n if top_n is None else top_n
        if not candidates or limit <= 0:
            return []

        capped = list(candidates[: self.max_candidates])
        scores = self.score_pairs(query, [c.content for c in capped])
        if len(scores) != len(capped):
            raise ValueError(
                f"Reranker returned {len(scores)} scores for {len(capped)} candidates."
            )

        ranked = sorted(
            (
                (idx, chunk, score)
                for idx, (chunk, score) in enumerate(zip(capped, scores, strict=True))
            ),
            key=lambda item: (-item[2], item[0]),
        )

        return [replace(chunk, score=score) for _, chunk, score in ranked[:limit]]
