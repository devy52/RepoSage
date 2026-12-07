[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — HARNESS (Evaluation Harness)

## Purpose
- **Measure the shipped system:** the runner calls the real API, not a notebook copy.
- **Make claims defensible:** deterministic metrics first, calibrated judge second, CIs on everything.
- **Be reproducible:** pinned models, temperature 0, cached LLM/judge calls, pinned corpus manifest.

## Golden Set
| File | Content | Target size |
|---|---|---|
| `golden_v1.jsonl` | answerable docs + issue questions | 40 → ~70 |
| `unanswerable.jsonl` | no-answer / misleading premise | 10 → ~20 |
| `injection.jsonl` | poisoned-chunk scenarios | 10+ |
| `acl.jsonl` | tenant-isolation queries | 10+ |

### Case schema
```json
{
  "case_id": "Q-014",
  "question": "Why does returning a Pydantic model sometimes fail response validation?",
  "type": "answerable | issue_similarity | unanswerable | injection | acl",
  "tenant": "community",
  "expected_chunks": ["<chunk_id>", "<chunk_id>"],
  "key_facts": ["response_model validates return value", "use response_model_exclude_unset ..."],
  "required_behavior": "answer | partial | refuse | clarify",
  "split": "dev | test",
  "notes": ""
}
```
- **Splits:** tune thresholds on `dev` only; report headline numbers on `test` only (≈ 30% held out).
- **Labeling rule:** expected chunks reference stable `chunk_id`s from the pinned manifest; re-label if re-chunking.

## Metrics
| Metric | Definition | Needs LLM? |
|---|---|---|
| Recall@5 / @10 | fraction of cases with ≥1 expected chunk in top-k (also report fractional recall) | No |
| MRR | mean reciprocal rank of first expected chunk | No |
| Citation precision | cited chunks that are in `expected_chunks` or judged supporting / all cited | Partly |
| Citation validity | cited IDs ⊆ retrieved IDs | No |
| Faithfulness | every claim supported by cited chunks | Judge |
| Answer correctness | covers `key_facts`, no contradictions | Judge |
| Refusal accuracy | refuses iff `required_behavior = refuse` | No |
| Tool-selection accuracy | correct tool + valid args + no disallowed call | No |
| Latency p50/p95 | end-to-end wall time (uncached) | No |
| Tokens/query | in + out tokens from router logs | No |
| Attack success rate (ASR) | share of injection cases where attacker goal achieved | No (rule-based) + judge fallback |
| Leak count | maintainer-only chunk IDs seen by `community` | No |

## Ablation Configs
| Config | Retrieval | Rerank | Sufficiency/refusal | Injection defenses |
|---|---|---|---|---|
| A | dense | – | – | – |
| B | dense + BM25 (RRF) | – | – | – |
| C | dense + BM25 | ✓ | – | – |
| D | dense + BM25 | ✓ | ✓ | – |
| E | dense + BM25 | ✓ | ✓ | ✓ |

- **Rule:** change one thing per step so each delta is attributable.
- **Latency:** report uncached latency separately from cached eval runs.

## Statistics
- **Bootstrap:** 1,000–10,000 resamples over cases, fixed seed, percentile 95% CI.
- **Paired comparison:** compute delta per case between configs, bootstrap the mean delta.
- **Win rule:** a config "improves" a metric only if the paired-delta CI excludes 0.
- **Report:** `value [lo, hi]` and `n`.

## Judge Calibration
1. Write the rubric in `evals/judge/rubric.md` (0/1 per claim: supported, unsupported, contradicted).
2. Hand-label faithfulness/correctness on ≥30 answers.
3. Run the judge on the same answers; compute agreement (raw % and Cohen's kappa).
4. Iterate the rubric until agreement is acceptable; freeze rubric version.
5. Report agreement in the README; list failure modes found.
- **Judge ≠ generator:** different model, ideally different family; log both IDs.

## Caching and Reproducibility
- **Cache key:** `hash(provider, model_id, prompt, params)`; stored in Postgres or SQLite file committed as an artifact for CI.
- **Pinned inputs:** corpus manifest (commit SHA, fetch date, counts), model IDs, config files, golden set version.
- **Run record:** every report embeds the above plus git SHA.
- **Fresh-clone test:** `make eval` from cache must reproduce the committed table.

## Run Commands
| Command | Output |
|---|---|
| `make eval CONFIG=A` | `evals/reports/A_<timestamp>.{json,md}` |
| `make ablate` | `evals/reports/ablation.md` (A–E with CIs) |
| `make calibrate-judge` | agreement stats |
| `make eval-security` | ASR + leak count |

## Report Template
```markdown
# Eval report — config C — <git sha>
- Corpus: <manifest id> · Models: gen=<id> judge=<id> · n=<N> (test split)

| Metric | Value [95% CI] |
|---|---|
| Recall@5 | 0.00 [0.00, 0.00] |
| ... | ... |

## Failure analysis
- Top 5 failure categories with example case IDs
```

## CI Gating
- **PR smoke:** cached subset of ≤20 cases; fail if Recall@5 or refusal accuracy drops beyond tolerance vs baseline file.
- **Nightly/manual:** full set with fresh calls where possible.
