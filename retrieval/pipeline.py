"""Retrieval Pipeline Assembly Module.

Purpose:
    Assembles retrieval stages corresponding to ablation configs A–E:
    A (dense only), B (dense + BM25 via RRF), and C/D/E (hybrid + cross-encoder rerank).

Inputs:
    Query string, RetrievalFilter (ACL & metadata constraints), and ablation config ID.

Outputs:
    PipelineResult containing final ordered chunks, candidate count, and rerank flag.

Architecture Fit:
    Located in `retrieval/pipeline.py`. Consumed by `agent/orchestrator.py`,
    `api/routes/ask.py`, and `evals/runner.py`.
"""

from dataclasses import dataclass

from retrieval.acl import RetrievalFilter, assert_chunks_within_acl, validate_allowed_acls
from retrieval.dense import DEFAULT_DENSE_TOP_K, RetrievedChunk
from retrieval.fusion import DEFAULT_RRF_K, HybridRetriever, SearchBackend
from retrieval.rerank import DEFAULT_RERANK_CANDIDATE_CAP, CrossEncoderReranker

VALID_CONFIGS: frozenset[str] = frozenset({"A", "B", "C", "D", "E"})
DEFAULT_FINAL_TOP_K: int = 5


@dataclass
class PipelineResult:
    """Result returned by RetrievalPipeline.retrieve."""

    config: str
    chunks: list[RetrievedChunk]
    candidate_count: int
    reranked: bool


class RetrievalPipeline:
    """Configurable retrieval orchestrator supporting ablation configs A through E."""

    def __init__(
        self,
        dense_retriever: SearchBackend,
        sparse_retriever: SearchBackend | None = None,
        reranker: CrossEncoderReranker | None = None,
        rrf_k: int = DEFAULT_RRF_K,
        dense_top_k: int = DEFAULT_DENSE_TOP_K,
        sparse_top_k: int = DEFAULT_DENSE_TOP_K,
        rerank_candidates: int = DEFAULT_RERANK_CANDIDATE_CAP,
        final_top_k: int = DEFAULT_FINAL_TOP_K,
    ) -> None:
        """Initialize the RetrievalPipeline with stage backends and hyper-parameters."""
        self.dense_retriever = dense_retriever
        self.sparse_retriever = sparse_retriever
        self.reranker = reranker
        self.rrf_k = rrf_k
        self.dense_top_k = dense_top_k
        self.sparse_top_k = sparse_top_k
        self.rerank_candidates = rerank_candidates
        self.final_top_k = final_top_k

    def retrieve(
        self,
        query: str,
        filters: RetrievalFilter,
        config: str = "C",
        top_k: int | None = None,
    ) -> PipelineResult:
        """Execute retrieval according to the requested ablation configuration."""
        validate_allowed_acls(filters.allowed_acls)
        cfg = config.upper().strip()
        if cfg not in VALID_CONFIGS:
            raise ValueError(
                f"Invalid retrieval config '{config}'. Expected one of {sorted(VALID_CONFIGS)}."
            )

        final_k = top_k if top_k is not None else self.final_top_k

        if cfg == "A":
            chunks = self.dense_retriever.search(query, filters=filters, top_k=final_k)
            assert_chunks_within_acl(chunks, filters)
            return PipelineResult(
                config=cfg,
                chunks=chunks,
                candidate_count=len(chunks),
                reranked=False,
            )

        if self.sparse_retriever is None:
            raise ValueError(f"sparse_retriever is required for retrieval config '{cfg}'.")

        if cfg == "B":
            hybrid = HybridRetriever(
                dense_retriever=self.dense_retriever,
                sparse_retriever=self.sparse_retriever,
                rrf_k=self.rrf_k,
                dense_top_k=self.dense_top_k,
                sparse_top_k=self.sparse_top_k,
                candidate_limit=final_k,
            )
            chunks = hybrid.search(query, filters=filters, top_k=final_k)
            assert_chunks_within_acl(chunks, filters)
            return PipelineResult(
                config=cfg,
                chunks=chunks,
                candidate_count=len(chunks),
                reranked=False,
            )

        # Configs C, D, and E fuse hybrid candidates then apply cross-encoder reranking
        if self.reranker is None:
            raise ValueError(f"reranker is required for retrieval config '{cfg}'.")

        hybrid = HybridRetriever(
            dense_retriever=self.dense_retriever,
            sparse_retriever=self.sparse_retriever,
            rrf_k=self.rrf_k,
            dense_top_k=self.dense_top_k,
            sparse_top_k=self.sparse_top_k,
            candidate_limit=self.rerank_candidates,
        )
        candidates = hybrid.search(query, filters=filters, top_k=self.rerank_candidates)
        reranked = self.reranker.rerank(query, candidates, top_n=final_k)
        assert_chunks_within_acl(reranked, filters)
        return PipelineResult(
            config=cfg,
            chunks=reranked,
            candidate_count=len(candidates),
            reranked=True,
        )
