# RepoSage Evaluation Report — Config A
- **Timestamp:** 2026-10-30T03:14:44.509191+00:00
- **Sample size:** 21 cases
- **Statistical method:** Bootstrap (1,000 resamples, 95% CI, fixed seed)

## Summary Metrics
| Metric | Mean [95% CI] |
|---|---|
| recall_at_5 | 0.976 [0.929, 1.000] |
| recall_at_10 | 0.976 [0.929, 1.000] |
| mrr | 0.762 [0.571, 0.952] |
| citation_precision | 0.238 [0.048, 0.429] |
| citation_validity | 1.000 [1.000, 1.000] |
| refusal_accuracy | 0.238 [0.048, 0.429] |
| latency_ms | 0.012 [0.009, 0.016] |

## Methodology & Governance
- **Code-level citation validity:** 100% cited IDs must exist in retrieved set.
- **Ablation baseline:** Ready for comparison in `make ablate`.