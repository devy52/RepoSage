[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — TRD (Technical Requirements & Design)

## Summary
- **What:** a cited-RAG + bounded-agent support copilot over the FastAPI repo (docs, issues, Discussions).
- **Problem solved:** see `PRD.md`; this doc covers how it is built, which requirement each part satisfies (R-IDs), and how it is verified.
- **Constraints:** free endpoints only (OpenRouter, NVIDIA Build), local embeddings/reranker, Docker Compose, solo developer.

## Concepts Involved
1. **Hybrid retrieval:** dense vectors + BM25 fused by Reciprocal Rank Fusion (RRF).
2. **Cross-encoder reranking:** a slower, more accurate second-stage scorer over top-N candidates.
3. **Structure-aware chunking:** headings, code blocks, issue threads as units.
4. **Retrieval-time ACLs:** the access filter lives in the SQL, before ranking.
5. **Evidence sufficiency:** abstain when retrieval confidence is low.
6. **Bounded agent:** a deterministic state machine with typed tools and a step cap.
7. **Human-in-the-loop write:** approval record required before any external action.
8. **Model routing:** role-based provider lists with fallback, retry, caching.
9. **LLM-as-judge calibration:** judge agreement measured against hand labels.
10. **Bootstrap confidence intervals:** statistical honesty on small eval sets.
11. **Indirect prompt injection:** treating retrieved text as untrusted data.

## Architecture
```mermaid
graph TD
    UI["Next.js UI"] --> API["FastAPI API"]
    API --> AUTH["Auth + Tenant Resolver"]
    AUTH --> ORCH["Orchestrator state machine"]
    ORCH --> PLAN["Planner"]
    ORCH --> RET["Retriever"]
    ORCH --> SUFF["Sufficiency check"]
    ORCH --> RESP["Responder"]
    ORCH --> TOOLS["Tool executor"]
    RET --> PG[("Postgres: pgvector + FTS + ACLs")]
    RET --> RERANK["Local cross-encoder"]
    RET --> EMB["Local embedder"]
    PLAN --> ROUTER["Model Router"]
    SUFF --> ROUTER
    RESP --> ROUTER
    ROUTER --> OR["OpenRouter free models"]
    ROUTER --> NV["NVIDIA Build endpoints"]
    ROUTER --> CACHE[("LLM response cache")]
    TOOLS --> GH["GitHub sandbox repo"]
    ORCH --> LF["Langfuse traces"]
    ORCH --> AUD[("Audit log table")]
    EVAL["EvalKit runner"] --> API
    EVAL --> ROUTER
    ING["Ingestion CLI"] --> PG
    ING --> EMB
```
**Why this shape**
- **Router in front of every model call:** one place for fallback, retry, caching, cost logging (R12).
- **ACL inside Retriever + Postgres:** access control cannot be bypassed by prompt or UI (R9).
- **Local embedder/reranker:** removes two rate-limited free dependencies.
- **Eval runner calls the real API:** metrics measure the shipped system, not a notebook copy.
- **Ingestion is a separate CLI:** idempotent, repeatable, versioned by corpus snapshot.

## Technology Choices
| Layer | Choice | Notes |
|---|---|---|
| API | FastAPI + Pydantic v2 | typed tool args, OpenAPI |
| UI | Next.js + TypeScript + Tailwind | chat, citations, approval, eval page |
| DB | Postgres 16 + pgvector | single store for vectors, FTS, ACLs, logs |
| Embeddings | `BAAI/bge-small-en-v1.5` (384-d), local | via sentence-transformers |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` or `BAAI/bge-reranker-base`, local | pick by Week 2 latency |
| LLMs | OpenRouter free models, NVIDIA Build fallback | IDs pinned in `configs/models.yaml` after Week 0 |
| Tracing | Langfuse (self-hosted) | per-step spans |
| Eval | EvalKit + bootstrap stats | `evals/` |
| CI | GitHub Actions | unit + cached eval subset |
| Fine-tune (optional) | PEFT/QLoRA on Kaggle/Colab T4 | Week 6 |

## Data Model
```mermaid
erDiagram
    TENANT ||--o{ USER : has
    TENANT ||--o{ DOCUMENT : owns
    DOCUMENT ||--o{ CHUNK : split_into
    USER ||--o{ CONVERSATION : starts
    CONVERSATION ||--o{ MESSAGE : contains
    MESSAGE ||--o{ RETRIEVAL_LOG : triggers
    RETRIEVAL_LOG }o--|| CHUNK : returned
    MESSAGE ||--o{ TOOL_CALL : invokes
    TOOL_CALL ||--o| APPROVAL : requires
    USER ||--o{ AUDIT_LOG : generates
    EVAL_RUN ||--o{ EVAL_RESULT : produces
    EVAL_CASE ||--o{ EVAL_RESULT : scored_in
    TENANT {
        uuid id PK
        text name
    }
    USER {
        uuid id PK
        uuid tenant_id FK
        text role
    }
    DOCUMENT {
        uuid id PK
        text source_type
        text url
        text acl_level
        jsonb meta
        text content_hash
    }
    CHUNK {
        uuid id PK
        uuid document_id FK
        text content
        vector embedding
        tsvector tsv
        text acl_level
        jsonb meta
    }
    TOOL_CALL {
        uuid id PK
        text tool
        jsonb args
        text status
    }
    APPROVAL {
        uuid id PK
        uuid approved_by FK
        text decision
    }
```
- **Why one DB:** vectors, FTS, ACLs, traces, and eval results in Postgres keeps the system reproducible with one container.
- **`acl_level` on both document and chunk:** chunk-level filter avoids a join on the hot path.
- **`content_hash`:** makes ingestion idempotent.

## Retrieval Spec
- **Dense:** `ORDER BY embedding <=> :q LIMIT 50` with `WHERE acl_level = ANY(:allowed)` and optional `source_type`, `state`, date filters.
- **Sparse:** `websearch_to_tsquery` + `ts_rank_cd` over `tsv`, same filters, `LIMIT 50`.
- **Fusion:** RRF, `score = Σ 1/(60 + rank_i)`, keep top 30.
- **Rerank:** cross-encoder over 30, keep top 5 (configurable).
- **Sufficiency:** pass if top rerank score ≥ threshold *and* LLM yes/no says evidence answers the question; thresholds tuned on the dev split, frozen before test split.
- **Allowed levels:** `community → [public]`, `maintainer → [public, maintainer]`.

## Key Flows

### Ask flow
```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant O as Orchestrator
    participant R as Retriever
    participant M as Model Router
    U->>A: POST /v1/ask (question)
    A->>A: resolve tenant, role, allowed ACL levels
    A->>O: run(question, allowed_levels)
    O->>M: plan (which sources, rewrite)
    M-->>O: plan JSON
    O->>R: search_docs / search_issues(filters)
    R-->>O: top-5 chunks + scores
    O->>M: sufficiency judgement
    M-->>O: sufficient yes/no
    alt sufficient
        O->>M: generate answer with citations
        M-->>O: answer + chunk IDs
        O->>O: verify cited IDs subset of retrieved
        O-->>A: cited answer
    else insufficient
        O-->>A: refuse or clarify
    end
    A-->>U: response + trace_id
```
- **Why verify cited IDs in code:** the LLM cannot cite what retrieval did not return (R5).

### Orchestrator states
```mermaid
stateDiagram-v2
    [*] --> Planning
    Planning --> Retrieving
    Retrieving --> Checking
    Checking --> Answering: sufficient
    Checking --> Clarifying: ambiguous
    Checking --> Refusing: insufficient
    Answering --> Drafting: reply requested
    Answering --> [*]
    Drafting --> AwaitingApproval
    AwaitingApproval --> Posting: approved
    AwaitingApproval --> [*]: rejected
    Posting --> [*]
    Clarifying --> [*]
    Refusing --> [*]
```
- **Why a state machine:** deterministic, testable transitions; step cap prevents loops.

### Approval-gated write
```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant DB as Postgres
    participant H as Human
    participant G as GitHub sandbox
    O->>DB: insert tool_call(status=pending)
    O-->>H: show draft + citations
    H->>DB: approve (user_id, timestamp)
    DB-->>O: approval record
    O->>G: create_draft_comment (sandbox token)
    G-->>O: comment URL
    O->>DB: audit_log(write, url)
```
- **Why approval is a DB record:** the tool executor refuses to run without a matching approval row; the UI is not the enforcement point.

## API Surface
| Endpoint | Purpose |
|---|---|
| `POST /v1/ask` | question → answer/refusal + trace |
| `POST /v1/drafts` | create reply draft from a conversation |
| `POST /v1/approvals/{id}` | approve/reject pending tool call |
| `POST /v1/feedback` | thumbs + correction |
| `GET /v1/traces/{id}` | trace for a response |
| `GET /v1/eval/runs` | list eval runs and metrics |
| `GET /healthz` | liveness |

## Trade-offs & Alternatives Considered
| Decision | Chosen → cost | Rejected → why |
|---|---|---|
| Vector store | pgvector → slower at huge scale, fine here | Qdrant/Weaviate → extra service for no benefit at this size |
| Agent framework | custom state machine → more code | LangGraph → faster start but hides control flow and adds dependency |
| Embeddings | local BGE-small → CPU latency | hosted embeddings → rate limits, non-reproducible |
| Judge | different free model + human calibration → noisy | same model as generator → self-preference bias |
| ACL | in SQL → query complexity | UI-only or post-filter → leak risk |
| Corpus | real FastAPI data → messy | synthetic tickets → metrics not credible |
| Queue | synchronous → blocks on slow calls | Celery/Temporal → unnecessary complexity |
| Fine-tune | optional last → may be cut | early fine-tune → no baseline to compare |

## Implementation Plan
| Phase | Task | Checkpoint |
|---|---|---|
| 0 | corpus count, provider test, repo scaffold | counts recorded, models pinned |
| 1 | docs ingestion, dense RAG, router+cache, UI skeleton | baseline A via `make eval` |
| 2 | issues/Discussions, BM25, rerank, refusal, labels to 50 | ablation A–D with CIs |
| 3 | agent, tools, tracing, sandbox write | end-to-end cited answer + approved draft |
| 4 | tenants, ACLs, audit, injection suite | 0 leaks, config E |
| 5 | Docker, CI evals, demo, README, set to ~100 | public repo + demo |
| 6 | optional QLoRA triage | compared against prompted baseline |

## Open Risks
| Risk | Mitigation |
|---|---|
| Thin issue data | Week 0 count; Discussions; switch repo |
| Free endpoint drift/limits | pin IDs, temp 0, cache, fallbacks |
| Noisy judge | human calibration, report agreement |
| Small eval set | bootstrap CIs, grow to ~100, claim only clear wins |
| Rerank latency on CPU | smaller reranker, top-N cap |
| Scope creep | `TASKS.md` cut order; locked non-goals |
| Simulated tenants look fake | state clearly in README; emphasize injection/leak tests |
