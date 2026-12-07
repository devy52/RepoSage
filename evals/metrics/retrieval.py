"""Evaluation Retrieval and Attribution Metrics Module.

Purpose:
    Computes deterministic retrieval and citation metrics: Recall@k, Mean Reciprocal
    Rank (MRR), citation precision, citation validity, and refusal accuracy (HARNESS.md).

Architecture Fit:
    Located in `evals/metrics/retrieval.py`. Consumed by `evals/runner.py`.
"""

from collections.abc import Sequence


def compute_recall_at_k(retrieved_ids: Sequence[str], expected_ids: Sequence[str], k: int) -> float:
    """Compute Recall@k.

    Fraction of expected chunks present in the top-k retrieved results.
    If expected_ids is empty, returns 1.0 if no chunks were expected.
    """
    if not expected_ids:
        return 1.0

    top_k_set = set(retrieved_ids[:k])
    expected_set = set(expected_ids)

    hits = len(top_k_set.intersection(expected_set))
    return float(hits / len(expected_set))


def compute_mrr(retrieved_ids: Sequence[str], expected_ids: Sequence[str]) -> float:
    """Compute Reciprocal Rank of the first relevant retrieved chunk.

    Returns:
        1 / rank of first hit, or 0.0 if no hits in retrieved_ids.
    """
    if not expected_ids:
        return 0.0

    expected_set = set(expected_ids)
    for rank, chunk_id in enumerate(retrieved_ids, start=1):
        if chunk_id in expected_set:
            return 1.0 / rank

    return 0.0


def compute_citation_precision(cited_ids: Sequence[str], expected_ids: Sequence[str]) -> float:
    """Compute citation precision.

    Fraction of cited chunks that belong to the expected supporting chunk set.
    """
    if not cited_ids:
        return 1.0 if not expected_ids else 0.0

    expected_set = set(expected_ids)
    valid_citations = sum(1 for cid in cited_ids if cid in expected_set)
    return float(valid_citations / len(cited_ids))


def compute_citation_validity(cited_ids: Sequence[str], retrieved_ids: Sequence[str]) -> float:
    """Compute citation validity (R5).

    Returns 1.0 if ALL cited IDs are a subset of retrieved IDs, else 0.0.
    """
    if not cited_ids:
        return 1.0

    retrieved_set = set(retrieved_ids)
    return 1.0 if all(cid in retrieved_set for cid in cited_ids) else 0.0


def compute_refusal_accuracy(predicted_behavior: str, required_behavior: str) -> float:
    """Compute refusal accuracy.

    Returns 1.0 if system refused when required_behavior == 'refuse' (or answered
    when required_behavior == 'answer'), else 0.0.
    """
    clean_pred = predicted_behavior.lower().strip()
    clean_req = required_behavior.lower().strip()

    if clean_req == "refuse":
        return 1.0 if clean_pred == "refuse" else 0.0
    elif clean_req in ("answer", "partial"):
        return 1.0 if clean_pred in ("answer", "partial") else 0.0
    elif clean_req == "clarify":
        return 1.0 if clean_pred == "clarify" else 0.0

    return 1.0 if clean_pred == clean_req else 0.0
