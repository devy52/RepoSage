# RepoSage Ablation Report
- **Timestamp:** 2026-12-07T05:39:50.363792+00:00
- **Execution mode:** `dry_run`
- **Sample size:** 70 cases
- **Statistical method:** Bootstrap (1,000 resamples, 95% CI, seed=42)
- **Note:** Executed in `dry_run` mode (no live Postgres/pipeline attached); metrics reflect deterministic harness wiring only.

## Ablation Table
| Config | Recall@5 [95% CI] | MRR [95% CI] | Citation Precision [95% CI] | Citation Validity [95% CI] | Refusal Acc. [95% CI] |
|---|---|---|---|---|---|
| A | 0.929 [0.886, 0.971] | 0.700 [0.614, 0.800] | 0.300 [0.200, 0.386] | 1.000 [1.000, 1.000] | 0.300 [0.200, 0.386] |
| B | 0.929 [0.886, 0.971] | 0.700 [0.614, 0.800] | 0.300 [0.200, 0.386] | 1.000 [1.000, 1.000] | 0.300 [0.200, 0.386] |
| C | 0.929 [0.886, 0.971] | 0.700 [0.614, 0.800] | 0.300 [0.200, 0.386] | 1.000 [1.000, 1.000] | 0.300 [0.200, 0.386] |
| D | 0.929 [0.886, 0.971] | 0.700 [0.614, 0.800] | 0.300 [0.200, 0.386] | 1.000 [1.000, 1.000] | 0.300 [0.200, 0.386] |
| E | 0.929 [0.886, 0.971] | 0.700 [0.614, 0.800] | 0.300 [0.200, 0.386] | 1.000 [1.000, 1.000] | 0.300 [0.200, 0.386] |

## Paired Stepwise Deltas (ADR-009)
| Comparison | Metric | Delta [95% CI] | Significant (CI excludes 0)? |
|---|---|---|---|
| B vs A | recall_at_5 | 0.000 [0.000, 0.000] | No |
| B vs A | mrr | 0.000 [0.000, 0.000] | No |
| B vs A | citation_precision | 0.000 [0.000, 0.000] | No |
| B vs A | refusal_accuracy | 0.000 [0.000, 0.000] | No |
| C vs B | recall_at_5 | 0.000 [0.000, 0.000] | No |
| C vs B | mrr | 0.000 [0.000, 0.000] | No |
| C vs B | citation_precision | 0.000 [0.000, 0.000] | No |
| C vs B | refusal_accuracy | 0.000 [0.000, 0.000] | No |
| D vs C | recall_at_5 | 0.000 [0.000, 0.000] | No |
| D vs C | mrr | 0.000 [0.000, 0.000] | No |
| D vs C | citation_precision | 0.000 [0.000, 0.000] | No |
| D vs C | refusal_accuracy | 0.000 [0.000, 0.000] | No |
| E vs D | recall_at_5 | 0.000 [0.000, 0.000] | No |
| E vs D | mrr | 0.000 [0.000, 0.000] | No |
| E vs D | citation_precision | 0.000 [0.000, 0.000] | No |
| E vs D | refusal_accuracy | 0.000 [0.000, 0.000] | No |