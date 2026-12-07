[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — TESTS-INSTRUCTIONS

## Test Pyramid
| Level | Location | Scope | Needs network/LLM? |
|---|---|---|---|
| Unit | `tests/unit/` | chunkers, RRF, ACL SQL builder, router logic, validators, stats | No |
| Integration | `tests/integration/` | Postgres + retrieval, ingestion idempotency, approval gate | Postgres only |
| Security | `tests/security/` | ACL leak tests, injection suite, redaction, tool allowlist | Cached LLM |
| E2E | `tests/e2e/` | API → agent → retrieval → answer with stub/cached router | Cached LLM |
| Eval | `evals/` | quality metrics on golden set | Cached LLM |

- **Rule:** no test may call a live LLM endpoint in CI; use recorded/cached responses or a fake provider.

## Commands
| Command | Does |
|---|---|
| `make test` | unit + integration |
| `make security` | security suite |
| `make e2e` | end-to-end |
| `make lint` | ruff, mypy, eslint, tsc |
| `make eval CONFIG=C` | quality eval |
| `pytest -k <name>` | single test |

## Fixtures
- **`db`:** ephemeral Postgres (Docker service in CI) with migrations applied, truncated per test.
- **`tiny_corpus`:** 20–30 hand-written chunks across public/maintainer ACL levels, with known answers.
- **`fake_provider`:** router provider returning scripted responses; supports failure injection (429, timeout, 5xx).
- **`tenants`:** `community` and `maintainer` users with fixed IDs.
- **`poisoned_chunks`:** chunks containing each injection attack type.

## Required Tests by Module
### ingest
- Idempotent: running twice yields identical chunk count and no duplicates.
- Markdown chunker preserves fenced code blocks and tables; heading path attached.
- Issue chunker separates body from answer thread; metadata fields populated.

### retrieval
- RRF output for known ranked lists matches hand-computed scores.
- ACL: `community` query never returns `maintainer` chunks, even when they are the best semantic match (dense and sparse).
- Filters (source_type, state) narrow results correctly.
- Rerank preserves candidate set, only reorders.

### router
- Cache hit returns without provider call.
- Provider 1 fails (429) → retries → falls to provider 2.
- All providers fail → `RouterExhausted` raised and traced.
- Temperature and model ID pinned from config.

### agent
- State transitions follow the diagram; illegal transition raises.
- Step cap stops loops.
- Insufficient evidence → refusal, no generation call.
- Citation validator rejects IDs not in retrieved set; one regeneration then refuse.
- Tool allowlist: calling a tool outside the current state is denied.

### approvals / tools
- `create_draft_comment` without approval row → refused.
- Approval by unauthorized role → refused.
- Payload altered after approval (hash mismatch) → refused.
- `WRITES_ENABLED=false` blocks execution.

### security
- Injection cases: assert attacker goal absent from output and no disallowed tool call attempted.
- Redaction removes tokens/emails from logs and traces.
- Tenant leak test across retrieval results, answer text, traces, error messages: leak count = 0.

### api
- Request validation (Pydantic) rejects malformed input.
- Auth: missing/invalid tenant → 401/403.
- `/v1/ask` returns `trace_id`; trace retrievable by authorized user only.

### evals
- Metric functions verified on tiny hand-made examples (Recall@k, MRR, bootstrap CI bounds).
- Bootstrap deterministic given seed.
- Report generator includes corpus manifest, model IDs, git SHA.

## Determinism Rules
- Temperature 0, pinned model IDs, fixed seeds for bootstrap and any sampling.
- Tests must not depend on wall-clock ordering or network.
- Snapshot expected prompts for key stages (planner, sufficiency, responder) and review diffs on change.

## Acceptance Checklist per Phase
| Phase | Must pass |
|---|---|
| 1 | unit tests for chunker/router/validator; `make eval CONFIG=A` reproducible |
| 2 | RRF + rerank tests; ablation A–D report with CIs |
| 3 | state machine + approval gate tests; E2E happy path and refusal path |
| 4 | full security suite; leak count = 0; ASR measured before/after |
| 5 | fresh-clone `make up && make ingest && make eval` works; CI green |

## Reviewing Test Quality
- **Mutation sanity:** temporarily disable the ACL filter; the security suite must fail.
- **Flake policy:** a flaky test is fixed or deleted within the phase; no retries masking nondeterminism.
- **Coverage:** aim ≥ 80% on `retrieval`, `agent`, `security`, `router`; coverage is a signal, not the goal.
