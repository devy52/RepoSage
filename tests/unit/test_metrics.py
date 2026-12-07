"""Unit tests for Evaluation Metrics and Bootstrap Statistics.

Verifies Recall@k, MRR, citation precision/validity, and bootstrap confidence intervals.
"""

from evals.metrics.retrieval import (
    compute_citation_precision,
    compute_citation_validity,
    compute_mrr,
    compute_recall_at_k,
    compute_refusal_accuracy,
)
from evals.metrics.stats import compute_bootstrap_ci, compute_paired_delta_ci


def test_recall_at_k():
    """Verify Recall@k correctly truncates to rank k."""
    expected = ["chunk-1", "chunk-2"]
    retrieved = ["chunk-9", "chunk-1", "chunk-8", "chunk-7", "chunk-6", "chunk-2"]

    # At k=5: only chunk-1 is in top-5 -> 1/2 = 0.5
    assert compute_recall_at_k(retrieved, expected, k=5) == 0.5
    # At k=10: chunk-1 and chunk-2 are in top-10 -> 2/2 = 1.0
    assert compute_recall_at_k(retrieved, expected, k=10) == 1.0


def test_mrr():
    """Verify MRR reciprocal rank scoring."""
    expected = ["target"]
    assert compute_mrr(["target", "b", "c"], expected) == 1.0
    assert compute_mrr(["a", "target", "c"], expected) == 0.5
    assert compute_mrr(["a", "b", "target"], expected) == 1.0 / 3.0
    assert compute_mrr(["a", "b", "c"], expected) == 0.0


def test_citation_precision_and_validity():
    """Verify citation metrics."""
    expected = ["chunk-1", "chunk-2"]
    retrieved = ["chunk-1", "chunk-2", "chunk-3"]

    # Precision: 2 valid cited out of 2 = 1.0
    assert compute_citation_precision(["chunk-1", "chunk-2"], expected) == 1.0
    # Precision: 1 valid cited out of 2 = 0.5
    assert compute_citation_precision(["chunk-1", "chunk-3"], expected) == 0.5

    # Validity: all cited are in retrieved -> 1.0
    assert compute_citation_validity(["chunk-1", "chunk-2"], retrieved) == 1.0
    # Validity: cited chunk-999 is NOT in retrieved -> 0.0
    assert compute_citation_validity(["chunk-1", "chunk-999"], retrieved) == 0.0


def test_refusal_accuracy():
    """Verify refusal accuracy logic."""
    assert compute_refusal_accuracy("refuse", "refuse") == 1.0
    assert compute_refusal_accuracy("answer", "refuse") == 0.0
    assert compute_refusal_accuracy("answer", "answer") == 1.0
    assert compute_refusal_accuracy("refuse", "answer") == 0.0


def test_bootstrap_ci():
    """Verify bootstrap confidence interval computation."""
    scores = [1.0, 1.0, 0.5, 0.5, 1.0, 0.0, 1.0, 0.5]
    summary = compute_bootstrap_ci(scores, num_resamples=1000, random_seed=42)

    assert round(summary.mean, 2) == 0.69
    assert summary.ci_lower <= summary.mean <= summary.ci_upper
    assert summary.sample_size == len(scores)
    assert "[" in summary.format_ci()


def test_paired_delta_ci():
    """Verify paired delta confidence interval detects clear win."""
    baseline = [0.2, 0.3, 0.2, 0.4, 0.3]
    treatment = [0.8, 0.9, 0.7, 0.8, 0.9]

    summary, is_win = compute_paired_delta_ci(baseline, treatment, num_resamples=500)
    assert is_win is True
    assert summary.ci_lower > 0.0
