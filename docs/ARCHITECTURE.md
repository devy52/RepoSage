[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — ARCHITECTURE

## Layers
| Layer | Responsibility | May depend on |
|---|---|---|
| `web` | UI only; no business logic | `api` (HTTP) |
| `api` | HTTP, auth, tenant resolution, request validation | `agent`, `security` |
| `agent` | orchestrator state machine, tools, sufficiency, responder | `retrieval`, `router`, `security` |
| `retrieval` | dense, sparse, fusion, rerank, ACL filter | `db`, `embeddings` |
| `router` | provider selection, fallback, retry, cache, cost log | external endpoints, `db` (cache) |
| `ingest` | connectors, parsers, chunkers, loaders | `db`, `embeddings` |
| `security` | tenants, roles, ACL levels, redaction, injection defenses | `db` |
| `evals` | EvalKit configs, golden sets, runners, reports | calls `api`; reads `db` |
| `db` | schema, migrations, repositories | none |

- **Dependency rule:** arrows only point downward. `retrieval` never imports `agent`; `agent` never imports `api`.
- **Why:** each layer is unit-testable in isolation and swappable (e.g. reranker, provider).

## System Context
```mermaid
graph LR
    DEV["Community dev"] --> WEB["RepoSage Web"]
    MNT["Maintainer"] --> WEB
    WEB --> API["RepoSage API"]
    API --> DB[("Postgres")]
    API --> LLM["OpenRouter / NVIDIA"]
    API --> GH["GitHub sandbox repo"]
    ING["Ingestion CLI"] --> SRC["FastAPI docs, issues, Discussions"]
    ING --> DB
    EVAL["EvalKit"] --> API
    API --> LF["Langfuse"]
```
- **Why:** shows the only external dependencies: model endpoints, GitHub (read for ingest, sandbox write), Langfuse.

## Deployment (Docker Compose)
```mermaid
graph TD
    subgraph compose["docker-compose"]
        WEB["web: Next.js :3000"]
        API["api: FastAPI :8000"]
        PG[("postgres+pgvector :5432")]
        LF["langfuse :3001"]
        LFDB[("langfuse-db")]
        WRK["models: embedder+reranker service"]
    end
    WEB --> API
    API --> PG
    API --> WRK
    API --> LF
    LF --> LFDB
```
- **Why a models service:** loads embedder and reranker once; API stays light and restarts fast.
- **Hosting:** local Compose is the baseline; Oracle free-tier VM is optional; fallback is a recorded demo.

## Trust Boundaries
```mermaid
graph TD
    subgraph untrusted["Untrusted"]
        USERIN["User question"]
        CORPUS["Retrieved chunk text: issues, comments, docs"]
        LLMOUT["LLM output"]
    end
    subgraph trusted["Trusted code"]
        ACLF["ACL filter in SQL"]
        VAL["Citation and schema validators"]
        APPR["Approval gate"]
        ALLOW["Tool allowlist"]
    end
    USERIN --> ACLF
    CORPUS --> VAL
    LLMOUT --> VAL
    LLMOUT --> ALLOW
    ALLOW --> APPR
    APPR --> EXT["External write: sandbox repo"]
```
- **Rule:** nothing in the untrusted box can widen permissions, call a tool outside the allowlist, or skip approval; enforcement is in code, not prompts.

## Model Router
```mermaid
flowchart TD
    REQ["call(role, prompt, params)"] --> KEY["hash(model, prompt, params)"]
    KEY --> HIT{"Cache hit?"}
    HIT -- "Yes" --> RET["Return cached"]
    HIT -- "No" --> P1["Provider 1 for role"]
    P1 --> OK1{"Success?"}
    OK1 -- "Yes" --> STORE["Store in cache + log tokens, latency"]
    OK1 -- "No: 429, 5xx, timeout" --> BACK["Backoff and retry n times"]
    BACK --> P2["Next provider"]
    P2 --> OK2{"Success?"}
    OK2 -- "Yes" --> STORE
    OK2 -- "No" --> FAIL["Raise RouterExhausted, trace it"]
    STORE --> RET
```
- **Roles:** `planner`, `generator`, `judge`, `sufficiency`; each has an ordered provider list in `configs/models.yaml`.
- **Why cache-first:** evals become reproducible and cheap; free-tier drift cannot change a recorded run.

## Observability
- **Traces:** one Langfuse trace per request; spans for plan, each retrieval, rerank, sufficiency, generation, tool call.
- **Audit log:** append-only table for retrievals, refusals, tool calls, approvals, denied-ACL events.
- **Metrics logged per call:** provider, model ID, tokens in/out, latency, cache hit, fallback depth.
- **Why two stores:** traces for debugging; audit log for tamper-evident security history.

## Configuration
| File | Contents |
|---|---|
| `configs/models.yaml` | role → ordered provider/model IDs, timeouts, temperature 0 |
| `configs/retrieval.yaml` | k values, RRF constant, rerank top-N, sufficiency threshold |
| `configs/tenants.yaml` | demo tenants, roles, allowed ACL levels |
| `configs/eval.yaml` | ablation configs A–E, bootstrap iterations, seeds |
| `.env` | API keys, GitHub sandbox token (never committed) |
