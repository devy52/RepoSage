[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — PRD

## Problem
- **Support load:** open-source maintainers and new contributors answer the same FastAPI questions repeatedly. Answers are scattered across docs, closed issues, and Discussions.
- **Search fails:** keyword search over GitHub misses semantically similar issues. Docs search misses "why does my specific case fail" questions.
- **AI answers are untrusted:** generic chatbots hallucinate API behaviour and cite nothing. Support teams cannot ship them without evidence and a refusal path.
- **Portfolio problem (the owner's):** most GenAI portfolio projects are demos with no measurement. This project exists to show a *measured, secured, deployed* RAG + agent system on real data.
- **Why now:** free-tier LLM endpoints and local embedding/rerank models make a credible, zero-cost build possible.

## Target User
- **Primary — Community developer:** asks "why does X fail / how do I do Y" and wants a cited answer plus similar past issues.
- **Secondary — Maintainer/triager:** wants a cited draft reply for an incoming issue, reviewed before anything is posted.
- **Meta-user — Hiring manager / interviewer:** inspects the README, eval table, and demo to judge engineering depth.

## Goals
- **Grounded answers:** every claim cites a retrieved chunk; unsupported questions are refused.
- **Measured quality:** a reproducible ablation table (naive → hybrid → rerank → refusal → injection defenses) with confidence intervals.
- **Safe actions:** no external write happens without explicit human approval, and only to a sandbox repo.
- **Access control:** content tagged `maintainer` never reaches a `community` user, enforced at retrieval.
- **Zero-cost reproducibility:** whole system runs on free endpoints plus local models; one command reproduces the eval.

## Non-Goals
- **Other connectors:** Slack, Jira, Stripe, Notion, Google Drive.
- **Multi-company SaaS:** onboarding, billing, tenant self-service.
- **A/B testing infrastructure** and online experimentation.
- **Large-scale data engineering** or Kubernetes/MLOps.
- **Autonomous agents:** the agent is a bounded state machine, not a free-roaming planner.
- **Real customer claims:** tenants are simulated over public data; the README says so.

## Requirements

### Must-have
| ID | Requirement |
|---|---|
| R1 | Ingest FastAPI docs (Markdown) with heading-aware chunking, preserving code blocks and tables |
| R2 | Ingest GitHub issues and Discussions (title, body, labels, state, resolution/answer) |
| R3 | Hybrid retrieval: dense + BM25, fused with RRF, with metadata filters |
| R4 | Cross-encoder reranking of top candidates |
| R5 | Inline citations mapped to chunk IDs; code validates cited IDs were retrieved |
| R6 | Evidence-sufficiency check with refuse / clarify behaviour |
| R7 | Tools: `search_docs`, `search_issues`, `draft_reply` |
| R8 | One approval-gated write: `create_draft_comment` to a sandbox repo |
| R9 | Two tenants (`maintainer`, `community`) with ACLs enforced inside retrieval |
| R10 | Prompt-injection test suite with attack-success-rate measurement |
| R11 | Eval harness (EvalKit) with golden set, calibrated judge, bootstrap CIs |
| R12 | Model router with provider fallbacks, retries, and response cache |
| R13 | Full tracing and audit log of retrievals, tool calls, refusals, approvals |
| R14 | Dockerized stack, CI eval smoke test, public README with results |

### Should-have
- **Query rewriting** for multi-hop questions.
- **PII/secret redaction** before logging.
- **Feedback capture** (thumbs up/down) feeding the golden-set backlog.
- **Eval dashboard** page (or generated Markdown report).
- **Recorded demo** or hosted demo.

### Won't-have (this iteration)
- Fine-tuning *before* the baseline eval exists.
- Image/screenshot understanding.
- Streaming voice or chat integrations.
- Auto-posting without approval, ever.

## User Flow
```mermaid
flowchart TD
    A["Open RepoSage"] --> B["Select tenant: community or maintainer"]
    B --> C["Ask a question"]
    C --> D{"Enough evidence?"}
    D -- "No" --> E["Refusal or clarifying question"]
    E --> C
    D -- "Yes" --> F["Cited answer + similar issues"]
    F --> G{"Maintainer wants a reply?"}
    G -- "No" --> H["Give feedback thumbs up/down"]
    G -- "Yes" --> I["Review draft reply with citations"]
    I --> J{"Approve?"}
    J -- "Edit" --> I
    J -- "Reject" --> H
    J -- "Approve" --> K["Draft comment posted to sandbox repo"]
    K --> H
```
- **Why this shape:** refusal and approval are first-class branches, not error paths; they are the product's trust features.

## Success Metrics
| Metric | Target (to be confirmed by Week 2 baseline) |
|---|---|
| Recall@5 improvement, naive → full pipeline | Positive delta whose 95% bootstrap CI excludes 0 |
| Refusal accuracy on unanswerable cases | Reported with CI; goal ≥ baseline + clear margin |
| Citation precision | Reported with CI; every cited ID must exist in retrieved set (100%) |
| Cross-tenant leaks | 0 across the full ACL test set |
| Injection attack success rate | Lower after defenses than before, with CI |
| Judge–human agreement | Reported on labeled subset; rubric iterated until acceptable |
| Reproducibility | `make eval` reproduces the table from cache on a fresh clone |
| p95 latency | Reported, not hard-targeted (free endpoints vary) |

- **Rule:** report real numbers even if modest. Do not claim a win unless the CI clears.

## Open Questions
- **Corpus sufficiency:** are FastAPI issues thin because questions move to Discussions? Decide after the Week 0 count. Fallback: Discussions + issues, or a busier repo.
- **Free model availability:** which OpenRouter/NVIDIA models are stable enough to pin? Resolve in Week 0.
- **Judge model:** which free model is strongest as judge while differing from the generator?
- **Hosting:** Oracle free tier vs recorded demo only.
- **Golden-set size:** 50 first, ~100 later; confirm labeling time budget.
