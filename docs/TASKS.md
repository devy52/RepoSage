[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — TASKS

## Current state / Next step
- **Current state:** Core Phases 0–5 complete; Postgres+pgvector knowledge base populated (`141` FastAPI docs / `1,653` chunks + `42` Python files / `653` AST chunks = `2,306` 384-d chunks, `issues_ingested: false`, `discussions_ingested: false`). Resolved all open items in `docs/COMMENT_FEEDBACK.md` (`FB-001`, `FB-003`, `FB-004`, `FB-005`; ADR-015): canonical approval payload hash now binds `tenant_id` and sorted unique `cited_chunk_ids` with `\r\n`/`\r` → `\n` normalization and compact sorted JSON matching JS `JSON.stringify`, `drafts.py`/`approvals.py` enforce `draft.tenant_id == ctx.tenant_id` (`403`) and re-validate citations on approved bodies before recording approval (`400`), and `tests/unit/test_approvals.py` covers link-destination-only tampering. Verified `156 passed` (`pytest -q`), `ruff check .` (`0` errors), `scripts/check_imports.py` (`0` violations), and Python/JS SHA-256 parity.
- **Next step:** Fix `evals/runner.py` `heading_path` vs doc-slug mismatch and wire `ModelRouter` into `api/deps.py` when `OPENROUTER_API_KEY` / `NVIDIA_API_KEY` are configured; ingest GitHub issues/Discussions when ready.

Legend: `[ ]` todo · `[x]` done. Each phase ends with an exit criterion; do not start the next phase until it is met.

## Phase 0 — Pre-work (1–2 days)
- [x] T0.1 Create repo, scaffold tree from `CODEBASE_MAP.md`
- [x] T0.2 `docker-compose.yml` with Postgres+pgvector; `Makefile` stubs
- [x] T0.3 Count FastAPI issues vs Discussions with real answers; record in `docs/DECISIONS.md` (ADR-013)
- [x] T0.4 Test OpenRouter + NVIDIA endpoints; pick and pin model IDs per role in `configs/models.yaml`
- [x] T0.5 Pick judge model different from generator
- [x] T0.6 Create sandbox GitHub repo + fine-scoped token
- **Exit:** counts recorded, models pinned, repo boots.

## Phase 1 — Baseline RAG + eval (Week 1)
- [x] T1.1 DB schema + migrations (tenants, users, documents, chunks, logs, eval tables)
- [x] T1.2 Docs connector + markdown chunker
- [x] T1.3 Local embedder service; load docs
- [x] T1.4 Dense retrieval + answer generation with citations
- [x] T1.5 Model router + cache (providers: OpenRouter, NVIDIA)
- [x] T1.6 Citation validator (cited IDs ⊆ retrieved)
- [x] T1.7 Eval runner on EvalKit; retrieval metrics + bootstrap
- [x] T1.8 First 30 golden cases labeled
- [x] T1.9 UI skeleton: chat + citation drawer
- **Exit:** `make eval CONFIG=A` produces a reproducible baseline report.

## Phase 2 — Retrieval improvements (Week 2)
- [x] T2.1 Issues + Discussions connectors and thread chunker
- [x] T2.2 BM25 (FTS) + RRF fusion → config B
- [x] T2.3 Cross-encoder rerank → config C
- [x] T2.4 Sufficiency check + refusal/clarify → config D
- [x] T2.5 Golden set to 50 (include unanswerable)
- [x] T2.6 Judge rubric + calibration on labeled subset
- [x] T2.7 `make ablate` builds A–D table with CIs
- **Exit:** ablation table A–D with real numbers.

## Phase 3 — Agent + tools (Week 3)
- [x] T3.1 Orchestrator state machine
- [x] T3.2 Tools: `search_docs`, `search_issues`, `draft_reply`
- [x] T3.3 Langfuse tracing across all steps
- [x] T3.4 Approval model + `create_draft_comment` to sandbox
- [x] T3.5 Tool-selection eval cases + metric
- [x] T3.6 Draft review UI + approval modal
- **Exit:** realistic issue → cited answer → draft → approved sandbox comment.

## Phase 4 — Security (Week 4)
- [x] T4.1 Tenants, roles, ACL levels; seed maintainer-only content
- [x] T4.2 ACL filter in dense + sparse SQL
- [x] T4.3 Audit log + redaction
- [x] T4.4 Injection corpus + attack suite (4 attack types)
- [x] T4.5 Defenses: delimiting, instruction hierarchy, output checks, tool allowlist → config E
- [x] T4.6 Tenant leak test across results, answers, traces
- **Exit:** 0 leaks; ASR before/after with CI.

## Phase 5 — Ship (Week 5)
- [ ] T5.1 Full Compose bring-up from clean clone
- [x] T5.2 GitHub Actions: lint, tests, cached eval smoke, security subset
- [x] T5.3 Grow golden set toward ~100 (add adversarial/unanswerable)
- [x] T5.4 Eval dashboard page
- [x] T5.5 README with results table, limitations, demo video/GIF
- [ ] T5.6 Optional hosting on Oracle free tier
- **Exit:** public repo, reproducible commands, demo.

## Phase 6 — Optional fine-tune (Week 6)
- [ ] T6.1 Build 1–3k issue-triage examples from labeled issues
- [ ] T6.2 QLoRA on 1–3B model (Kaggle/Colab T4)
- [ ] T6.3 Compare vs prompted baseline: accuracy, latency, cost
- **Exit:** result published even if negative.

## Cut Order if Late
1. Fine-tune (Phase 6)
2. Query rewriting
3. Sandbox write action UI polish
4. Hosted demo (keep recorded demo)
- **Never cut:** ablation table, injection suite, bootstrap CIs, ACL tests.

## Definition of Done (any task)
- [ ] Code + unit tests merged
- [ ] Docs updated (`CODEBASE_MAP.md` / `DECISIONS.md` if structure or choices changed)
- [ ] No new network dependency without router + cache
- [ ] Traces visible in Langfuse for new flows
