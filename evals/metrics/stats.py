"""Bootstrap Statistics and Confidence Intervals Module.

Purpose:
    Computes non-parametric bootstrap confidence intervals (95% CI) and paired delta
    statistics to ensure statistical rigor and prevent overclaiming small eval deltas (ADR-009).

Architecture Fit:
    Located in `evals/metrics/stats.py`. Used by `evals/runner.py` for all metric reporting.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

DEFAULT_BOOTSTRAP_RESAMPLES: int = 1000
DEFAULT_CONFIDENCE_LEVEL: float = 0.95
DEFAULT_RANDOM_SEED: int = 42


@dataclass
class MetricSummary:
    """Statistical summary of an evaluation metric with bootstrap confidence intervals."""

    mean: float
    ci_lower: float
    ci_upper: float
    sample_size: int

    def format_ci(self, decimals: int = 3) -> str:
        """Format as 'mean [ci_lower, ci_upper]'."""
        return (
            f"{self.mean:.{decimals}f} [{self.ci_lower:.{decimals}f}, {self.ci_upper:.{decimals}f}]"
        )


def compute_bootstrap_ci(
    data: Sequence[float],
    num_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    confidence_level: float = DEFAULT_CONFIDENCE_LEVEL,
    random_seed: int = DEFAULT_RANDOM_SEED,
) -> MetricSummary:
    """Compute non-parametric bootstrap mean and percentile confidence interval.

    Args:
        data: Sequence of numeric scores (e.g., recall or accuracy per case).
        num_resamples: Number of bootstrap iterations.
        confidence_level: Desired coverage probability (e.g., 0.95 for 95% CI).
        random_seed: PRNG seed for deterministic evaluation runs.

    Returns:
        MetricSummary containing mean, ci_lower, ci_upper, and sample_size.
    """
    n = len(data)
    if n == 0:
        return MetricSummary(mean=0.0, ci_lower=0.0, ci_upper=0.0, sample_size=0)

    arr = np.array(data, dtype=np.float64)
    point_estimate = float(np.mean(arr))

    if n == 1 or np.all(arr == arr[0]):
        # Zero variance: bounds collapse to point estimate
        return MetricSummary(
            mean=point_estimate,
            ci_lower=point_estimate,
            ci_upper=point_estimate,
            sample_size=n,
        )

    rng = np.random.default_rng(random_seed)
    # Generate bootstrap sample indices: shape (num_resamples, n)
    indices = rng.integers(0, n, size=(num_resamples, n))
    bootstrap_samples = arr[indices]
    resampled_means = np.mean(bootstrap_samples, axis=1)

    alpha = 1.0 - confidence_level
    lower_pct = 100.0 * (alpha / 2.0)
    upper_pct = 100.0 * (1.0 - alpha / 2.0)

    ci_lower = float(np.percentile(resampled_means, lower_pct))
    ci_upper = float(np.percentile(resampled_means, upper_pct))

    return MetricSummary(
        mean=point_estimate,
        ci_lower=ci_lower,
        ci_upper=ci_upper,
        sample_size=n,
    )


def compute_paired_delta_ci(
    baseline_scores: Sequence[float],
    treatment_scores: Sequence[float],
    num_resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
    confidence_level: float = DEFAULT_CONFIDENCE_LEVEL,
    random_seed: int = DEFAULT_RANDOM_SEED,
) -> tuple[MetricSummary, bool]:
    """Compute paired differences between treatment and baseline configs.

    Returns:
        Tuple of (MetricSummary for delta, is_statistically_significant).
        Statistically significant if 95% CI excludes 0 (ADR-009).
    """
    if len(baseline_scores) != len(treatment_scores):
        raise ValueError("Baseline and treatment scores must have matching sample sizes.")

    deltas = [t - b for b, t in zip(baseline_scores, treatment_scores, strict=True)]
    summary = compute_bootstrap_ci(
        deltas,
        num_resamples=num_resamples,
        confidence_level=confidence_level,
        random_seed=random_seed,
    )

    # A win is claimed only if the confidence interval excludes zero
    is_win = (summary.ci_lower > 0.0) or (summary.ci_upper < 0.0)
    return summary, is_win
