[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — CODEBASE_MAP

> Planned layout. Update this file whenever a top-level module is added, moved, or removed.

## Tree
```text
reposage/
├── README.md
├── Makefile
├── docker-compose.yml
├── .env.example
├── configs/
│   ├── models.yaml          # role -> provider/model IDs (pinned)
│   ├── retrieval.yaml       # k, RRF, rerank, thresholds
│   ├── tenants.yaml         # tenants, roles, ACL levels
│   └── eval.yaml            # ablation configs A-E, seeds
├── docs/                    # this documentation set (incl. UI-SPEC.md)
├── db/
│   ├── migrations/          # SQL migrations
│   └── repositories/        # data-access functions
├── ingest/
│   ├── connectors/          # docs_md.py, python_code.py, github_issues.py, github_discussions.py
│   ├── chunkers/            # markdown.py, python_ast.py, issue_thread.py
│   ├── embed.py             # local embedder client
│   └── cli.py               # `reposage-ingest`
├── retrieval/
│   ├── dense.py
│   ├── sparse.py
│   ├── fusion.py            # RRF
│   ├── rerank.py
│   ├── acl.py               # allowed levels -> SQL filter
│   ├── pipeline.py          # config A..E assembly
│   └── postgres_backend.py  # session-scoped pgvector/FTS API wrapper
├── router/
│   ├── router.py            # role-based call(), fallback, retry
│   ├── providers/           # openrouter.py, nvidia.py
│   └── cache.py
├── agent/
│   ├── orchestrator.py      # state machine
│   ├── planner.py
│   ├── sufficiency.py
│   ├── responder.py         # generation + citation validation
│   └── tools/               # search_docs.py, search_issues.py, draft_reply.py, create_draft_comment.py
├── security/
│   ├── tenancy.py
│   ├── redaction.py
│   ├── injection_defenses.py
│   └── audit.py
├── api/
│   ├── main.py
│   ├── deps.py              # AppServices, tenant auth, rate limiter
│   ├── routes/              # ask.py, drafts.py, approvals.py, feedback.py, traces.py, eval.py
│   └── schemas.py           # Pydantic models
├── models_service/          # embedder + reranker HTTP service
├── evals/
│   ├── golden/              # golden_v1.jsonl, unanswerable.jsonl, injection.jsonl, acl.jsonl
│   ├── metrics/             # retrieval.py, answer.py, tools.py, stats.py (bootstrap)
│   ├── judge/               # rubric.md, calibrate.py
│   ├── runner.py            # integrates EvalKit
│   └── reports/             # generated Markdown + JSON
├── finetune/                # optional QLoRA notebooks/scripts
├── tests/
│   ├── unit/  integration/  security/  e2e/
├── web/                     # Next.js app
│   ├── app/                 # chat, eval, trace routes
│   └── components/          # AnswerCard, RefusalCard, SourceChip, ApprovalBanner...
├── scripts/                 # test_providers.py, check_imports.py, ci_eval_smoke.py
└── .github/workflows/       # ci.yml
```

## Entry Points
| Command | Does |
|---|---|
| `make up` | start Compose stack |
| `make ingest` | fetch + chunk + embed + load corpus, write manifest |
| `make eval CONFIG=C` | run golden set against config, write report |
| `make ablate` | run configs A–E and build the ablation table |
| `make test` | unit + integration |
| `make security` | ACL + injection suites |
| `make lint` | ruff, mypy, eslint, tsc |

## Dependency Rules
- `retrieval` → `db`, `models_service` only.
- `agent` → `retrieval`, `router`, `security`.
- `api` → `agent`, `security`; no direct SQL.
- `evals` → HTTP to `api` (never imports `api` directly) plus read access to `db` and public offline evaluation contracts (ADR-014); never imports `Orchestrator` runtime or `agent.tracing`.
- `web` → HTTP to `api` only.
- Violations are caught by an import-linter check in CI.

## Key Files to Read First
1. `agent/orchestrator.py` — control flow.
2. `retrieval/pipeline.py` — what each ablation config enables.
3. `retrieval/acl.py` — the access boundary.
4. `router/router.py` — fallback, caching.
5. `evals/runner.py` — how numbers are produced.

## Naming Conventions
- **Python:** snake_case, type hints required, Pydantic for all I/O.
- **IDs:** `chunk_id` = UUID; `case_id` = `Q-###`; `config` = single letter A–E.
- **Eval files:** JSONL, one case per line, versioned (`golden_v1.jsonl`).
