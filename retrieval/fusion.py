"""Reciprocal Rank Fusion (RRF) and Hybrid Retrieval Module.

Purpose:
    Combines ranked candidate lists from dense vector retrieval and sparse FTS/BM25
    retrieval using Reciprocal Rank Fusion (RRF) for ablation Config B.

Inputs:
    Multiple ranked lists of RetrievedChunk objects, or query + RetrievalFilter
    dispatched to dense and sparse SearchBackend instances.

Outputs:
    Fused, deduplicated list of RetrievedChunk instances ordered by descending RRF score.

Architecture Fit:
    Located in `retrieval/fusion.py`. Used by `retrieval/pipeline.py` (Config B–E)
    to combine `DenseRetriever` and `SparseRetriever` results prior to reranking.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk

DEFAULT_RRF_K: int = 60
DEFAULT_CANDIDATE_LIMIT: int = 30
DEFAULT_BACKEND_TOP_K: int = 50


class SearchBackend(Protocol):
    """Protocol implemented by dense and sparse retrieval backends."""

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Search and return ranked chunks matching the query and filters."""
        ...


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[RetrievedChunk]],
    rrf_k: int = DEFAULT_RRF_K,
    limit: int | None = DEFAULT_CANDIDATE_LIMIT,
) -> list[RetrievedChunk]:
    """Fuse multiple ranked candidate lists using Reciprocal Rank Fusion (RRF).

    Score formula: sum_i 1 / (rrf_k + rank_i), where rank_i is 1-based.
    Duplicate chunk IDs within a single ranked list are ignored after first occurrence.

    Args:
        ranked_lists: Sequence of ranked RetrievedChunk lists.
        rrf_k: Smoothing constant (default 60).
        limit: Maximum number of fused candidates to return (None for all).

    Returns:
        Fused list of new RetrievedChunk instances ordered by descending RRF score.

    Raises:
        ValueError: If rrf_k is negative.
    """
    if rrf_k < 0:
        raise ValueError("rrf_k must be non-negative.")

    rrf_scores: dict[str, float] = {}
    best_rank: dict[str, int] = {}
    chunk_map: dict[str, RetrievedChunk] = {}

    for ranked_list in ranked_lists:
        seen_in_list: set[str] = set()
        for rank, chunk in enumerate(ranked_list, start=1):
            cid = chunk.chunk_id
            if cid in seen_in_list:
                continue
            seen_in_list.add(cid)

            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))
            if cid not in best_rank or rank < best_rank[cid]:
                best_rank[cid] = rank
            if cid not in chunk_map:
                chunk_map[cid] = chunk

    sorted_ids = sorted(
        chunk_map.keys(),
        key=lambda cid: (-rrf_scores[cid], best_rank[cid], cid),
    )

    if limit is not None:
        sorted_ids = sorted_ids[:limit]

    return [replace(chunk_map[cid], score=rrf_scores[cid]) for cid in sorted_ids]


class HybridRetriever:
    """Fuses dense vector search and sparse FTS/BM25 search via RRF (Config B)."""

    def __init__(
        self,
        dense_retriever: SearchBackend,
        sparse_retriever: SearchBackend,
        rrf_k: int = DEFAULT_RRF_K,
        dense_top_k: int = DEFAULT_BACKEND_TOP_K,
        sparse_top_k: int = DEFAULT_BACKEND_TOP_K,
        candidate_limit: int = DEFAULT_CANDIDATE_LIMIT,
    ) -> None:
        """Initialize the HybridRetriever with dense and sparse backends."""
        self.dense_retriever = dense_retriever
        self.sparse_retriever = sparse_retriever
        self.rrf_k = rrf_k
        self.dense_top_k = dense_top_k
        self.sparse_top_k = sparse_top_k
        self.candidate_limit = candidate_limit

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Run dense and sparse search with identical filters and fuse via RRF."""
        dense_results = self.dense_retriever.search(query, filters=filters, top_k=self.dense_top_k)
        sparse_results = self.sparse_retriever.search(
            query, filters=filters, top_k=self.sparse_top_k
        )
        limit = top_k if top_k is not None else self.candidate_limit
        return reciprocal_rank_fusion(
            [dense_results, sparse_results],
            rrf_k=self.rrf_k,
            limit=limit,
        )
