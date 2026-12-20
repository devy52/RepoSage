[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — DECISIONS (ADR log)

Format: **Status** · **Context** · **Decision** · **Consequences**. Append new ADRs; never rewrite history, supersede instead.

| ID | Title | Status |
|---|---|---|
| ADR-001 | Narrow scope to one real repo (FastAPI) | Accepted |
| ADR-002 | Evaluation is the headline artifact | Accepted |
| ADR-003 | Postgres + pgvector as the single store | Accepted |
| ADR-004 | Custom state-machine agent, not a framework | Accepted |
| ADR-005 | Local embeddings and reranker | Accepted |
| ADR-006 | Model router with fallback + cache | Accepted |
| ADR-007 | ACLs enforced in retrieval SQL | Accepted |
| ADR-008 | Judge differs from generator, human-calibrated | Accepted |
| ADR-009 | Bootstrap CIs; claim only clear wins | Accepted |
| ADR-010 | Approval is a DB record enforced by the tool executor | Accepted |
| ADR-011 | Fine-tune is optional and last | Accepted |
| ADR-012 | Simulated tenants disclosed | Accepted |
| ADR-013 | FastAPI corpus confirmed (issues + Discussions) | Accepted |
| ADR-015 | Canonical Approval Payload Hash & Edit-Time Citation Re-Validation | Accepted |

## ADR-001 Narrow scope to one real repo
- **Context:** original idea (OpsPilot) had many connectors and a synthetic company; solo build would sprawl.
- **Decision:** one public project (FastAPI), docs + issues/Discussions, three tools, one write action.
- **Consequences:** credible real data; less "enterprise integration" breadth; FDE story is partial and stated as such.

## ADR-002 Evaluation is the headline artifact
- **Context:** hiring signal comes from measured improvement, not feature count.
- **Decision:** build the harness and baseline before optimizing; ablation table leads the README.
- **Consequences:** Week 1–2 prioritize eval over UI polish.

## ADR-003 Postgres + pgvector as the single store
- **Context:** need vectors, FTS, ACLs, logs, eval results.
- **Decision:** one Postgres instance.
- **Consequences:** simple ops, reproducible; not tuned for billions of vectors (out of scope).

## ADR-004 Custom state-machine agent
- **Context:** need explicit control, testability, and an interview-explainable design.
- **Decision:** hand-written orchestrator with typed tools and step cap.
- **Consequences:** more code than LangGraph; full control of transitions and logging.

## ADR-005 Local embeddings and reranker
- **Context:** free hosted endpoints are rate-limited and drift.
- **Decision:** `bge-small-en-v1.5` and a small cross-encoder run locally.
- **Consequences:** CPU latency; deterministic retrieval metrics.

## ADR-006 Model router with fallback + cache
- **Context:** free-tier endpoints fail and change.
- **Decision:** role-based router, ordered providers, retries, hash-keyed response cache.
- **Consequences:** reproducible evals; extra module to maintain.

## ADR-007 ACLs enforced in retrieval SQL
- **Context:** UI filtering can be bypassed; post-filtering can leak via ranking or logs.
- **Decision:** filter by `acl_level` before ranking in both dense and sparse queries.
- **Consequences:** tests must prove zero leaks across results, answers, and traces.

## ADR-008 Judge differs from generator, human-calibrated
- **Context:** LLM judges are noisy and self-preferring.
- **Decision:** different model family where possible; calibrate on hand labels; report agreement.
- **Consequences:** labeling effort; more credible numbers.

## ADR-009 Bootstrap CIs
- **Context:** n≈50–100 makes small deltas noise.
- **Decision:** 1,000+ bootstrap resamples per metric; call a win only if CI excludes zero.
- **Consequences:** some improvements will be reported as "not significant"; that is acceptable.

## ADR-010 Approval enforced by tool executor
- **Context:** UI-only confirmation is not a security control.
- **Decision:** `create_draft_comment` requires an `approvals` row from an authorized user.
- **Consequences:** write path tested independently of UI.

## ADR-011 Fine-tune optional and last
- **Context:** fine-tuning without a baseline proves nothing.
- **Decision:** only after config E is complete; cut first if late.
- **Consequences:** resume bullet for it is conditional.

## ADR-012 Simulated tenants disclosed
- **Context:** public data has no real tenants.
- **Decision:** README states tenants are simulated; value is in enforcement and tests.
- **Consequences:** honest framing.

## ADR-013 FastAPI corpus confirmed (issues + Discussions)
- **Status:** Accepted
- **Context:** FastAPI was suspected of having thin issue data due to routing community questions to GitHub Discussions.
- **Decision:** Confirmed FastAPI as the target repo. Measured corpus: 3,556 total issues (3,555 closed, 3,125 labeled `question`, 717 labeled `answered`), plus 40+ pages (1,000+) of Discussions in the `questions` category. We ingest official FastAPI documentation Markdown, answered issues, and resolved Discussions.
- **Consequences:** Threshold of ≥500 usable Q&A pairs is exceeded. Ingestion connectors must support both GitHub issues (REST) and Discussions (GraphQL/HTML/REST). No repository switch required.

## ADR-014 Offline Eval Contract Imports
- **Date:** 2026-12-07
- **Status:** accepted
- **Context:** `CODEBASE_MAP.md` originally forbade all `evals -> agent` imports to avoid coupling evaluation metrics to runtime orchestration loops. However, offline CI smoke evaluation (`evals/runner.py`) and tool-selection validation (`evals/metrics/tools.py`) run without a live HTTP API server and need shared Pydantic tool input schemas (`agent.tools.*`), state allowlists (`AgentState`, `STATE_TOOL_ALLOWLIST`), and offline stage evaluators (`Responder`, `SufficiencyChecker`, `Planner`).
- **Options considered:**
  - Option A: Allow read-only public contracts and schemas (`agent.tools.*`, `STATE_TOOL_ALLOWLIST`, `AgentState`, `agent.planner`, `agent.responder`, `agent.sufficiency`) in `evals/` while strictly forbidding `api.*`, `agent.tracing`, and `Orchestrator` runtime loops.
  - Option B: Duplicate Pydantic tool schemas and state allowlists inside `evals/`, or require launching HTTP `api` for every offline eval test.
- **Trade-off matrix:**

| Option | Single source of truth | Runtime decoupling | Maintenance cost | CI speed |
|---|---|---|---|---|
| Option A (Contract allowlist) | Yes | Preserved (`Orchestrator` / `api` blocked) | Low | Fast offline |
| Option B (Duplicate / HTTP-only) | No (drift risk) | Strict | High (duplicate schemas) | Slower |

- **Decision & rationale:** Adopt Option A. Sharing canonical Pydantic schemas and allowlists prevents silent schema drift while still keeping `evals/` blocked from importing `Orchestrator`, `agent.tracing`, or `api` internals.
- **Consequences:** Easier single-source schema validation and fast offline CI eval smoke runs; `scripts/check_imports.py` enforces the exact module/symbol boundary in CI.
- **Supersedes:** None (clarifies `CODEBASE_MAP.md` dependency rule for `evals`).

## ADR-015 Canonical Approval Payload Hash & Edit-Time Citation Re-Validation
- **Date:** 2026-12-20
- **Status:** accepted
- **Context:** External review feedback (`docs/COMMENT_FEEDBACK.md`: `FB-001`, `FB-003`, `FB-004`, `FB-005`) identified three approval-gate gaps: (1) `compute_draft_payload_hash()` omitted `tenant_id` and `cited_chunk_ids`, (2) Python `json.dumps()` default spacing diverged from browser `JSON.stringify()` and `body` line endings were not normalized, and (3) `POST /v1/approvals/{id}` did not re-validate edited `body` citations against the draft's evidence set.
- **Options considered:**
  - Option A: Hash `body`, `cited_chunk_ids` (sorted, deduped, trimmed), `issue_number`, `target_repo` (trimmed), and `tenant_id` (trimmed) with compact sorted JSON (`separators=(",", ":")`) and line-ending-only normalization (`\r\n`/`\r` → `\n`); require `tenant_id` on `DraftReplyInput`/`CreateDraftCommentInput`; enforce `draft.tenant_id == ctx.tenant_id` (`403`); re-validate citations on approved `effective_body` before recording approval (`400`).
  - Option B: Keep `tenant_id` and `cited_chunk_ids` optional and/or aggressively collapse whitespace in Markdown `body`.
- **Trade-off matrix:**

| Option | Cross-tenant binding | Markdown fidelity | Cross-language parity | Fail-closed safety |
|---|---|---|---|---|
| Option A (Required fields + CRLF-only + compact JSON) | Enforced (`403` + hash) | Preserved (indent-sensitive) | Exact (Python = JS) | Strong |
| Option B (Optional fields / whitespace collapse) | Weak (bypassable) | Risk (alters code blocks) | Mismatched if spacing differs | Weak |

- **Decision & rationale:** Adopt Option A. Binding `tenant_id` and canonicalized `cited_chunk_ids` prevents context-swap approvals; compact sorted JSON aligns backend and web digests byte-for-byte; normalizing only line endings avoids false tampering on CRLF/LF without hiding Markdown indentation or link-target edits; validating citations before `record_approval()` blocks ungrounded edits fail-closed.
- **Consequences:** Existing tests/callers must pass `tenant_id` (and `citations` when approving bodies containing `[chunk_id]`). `web/lib/types.ts`, `web/lib/api.ts`, and `web/app/drafts/[id]/page.tsx` carry `tenantId` and `citedChunkIds` into `computePayloadHash()`.
- **Supersedes:** None (extends ADR-010).
