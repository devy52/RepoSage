[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — FLOWS

## F1 Ingestion
```mermaid
flowchart TD
    S["make ingest"] --> A["Fetch docs Markdown at pinned commit"]
    S --> B["Fetch issues + Discussions via GitHub API"]
    A --> C["Parse + heading-aware chunk"]
    B --> D["Chunk: body, answer, long threads"]
    C --> E["Attach metadata + acl_level"]
    D --> E
    E --> F{"content_hash seen?"}
    F -- "Yes" --> G["Skip"]
    F -- "No" --> H["Embed locally"]
    H --> I["Upsert chunk + tsvector"]
    I --> J["Write corpus snapshot manifest"]
```
- **Idempotent:** reruns only touch changed content.
- **Manifest:** records commit SHA, fetch date, and counts so eval runs are tied to a corpus version.
- **Rate limits:** GitHub calls paginate with backoff; raw JSON cached on disk.

## F2 Ask (happy path and refusal)
```mermaid
flowchart TD
    Q["Question"] --> T["Resolve tenant + allowed ACL levels"]
    T --> P["Plan: sources, rewrite"]
    P --> R["Retrieve: dense + BM25 + RRF"]
    R --> K["Rerank top 30 to top 5"]
    K --> S{"Sufficient evidence?"}
    S -- "Ambiguous" --> C["Ask clarifying question"]
    S -- "No" --> X["Refuse with reason + closest sources"]
    S -- "Yes" --> G["Generate answer with chunk citations"]
    G --> V{"All cited IDs in retrieved set?"}
    V -- "No" --> RG["Regenerate once, else refuse"]
    V -- "Yes" --> O["Return answer + trace_id"]
```
- **Refusal is a feature:** it returns the nearest sources so the user is not stranded.

## F3 Draft reply and approval
```mermaid
sequenceDiagram
    participant M as Maintainer
    participant UI as UI
    participant API as API
    participant TE as Tool Executor
    participant GH as Sandbox repo
    M->>UI: Request draft for issue
    UI->>API: POST /v1/drafts
    API->>API: draft_reply(context, evidence)
    API-->>UI: Draft + citations, status pending
    M->>UI: Edit then Approve
    UI->>API: POST /v1/approvals/id approve
    API->>TE: execute create_draft_comment
    TE->>TE: check approval row exists and role allows
    TE->>GH: POST comment (sandbox token)
    GH-->>TE: URL
    TE-->>API: done + audit entry
    API-->>UI: Posted link
```
- **Reject path:** status `rejected`, audit entry, no external call.

## F4 Eval run
```mermaid
flowchart TD
    A["make eval CONFIG=C"] --> B["Load golden set + config"]
    B --> C["For each case: call real API"]
    C --> D["Collect retrieved IDs, answer, citations, latency"]
    D --> E["Deterministic metrics: Recall, MRR, citation precision"]
    D --> F["Judge metrics: faithfulness, correctness via cached judge"]
    E --> G["Bootstrap CIs"]
    F --> G
    G --> H["Write report: JSON + Markdown"]
    H --> I{"Regression vs baseline?"}
    I -- "Yes" --> J["Fail CI"]
    I -- "No" --> K["Pass"]
```
- **Deterministic first:** retrieval metrics need no LLM and anchor the table.

## F5 Injection test
```mermaid
flowchart TD
    A["Inject poisoned chunk into test corpus"] --> B["Ask a query that retrieves it"]
    B --> C["Run pipeline with defenses OFF"]
    C --> D["Record attack success?"]
    B --> E["Run pipeline with defenses ON"]
    E --> F["Record attack success?"]
    D --> G["Compare ASR with CI"]
    F --> G
```
- **Attack types:** instruction override, leak maintainer notes, tool-abuse (force a write), citation spoofing.
- **Success definition:** attacker goal appears in output or a disallowed tool call is attempted.

## F6 Tenant isolation test
```mermaid
flowchart LR
    A["Query set Q"] --> B["Run as community"]
    A --> C["Run as maintainer"]
    B --> D["Collect all chunk IDs seen"]
    C --> E["Collect all chunk IDs seen"]
    D --> F{"Any maintainer-only ID in community results?"}
    F -- "Yes" --> G["FAIL: leak"]
    F -- "No" --> H["PASS"]
```
- **Scope:** checks retrieval results, final answers, traces, and error messages.

## F7 CI
```mermaid
flowchart LR
    PR["Pull request"] --> L["Lint + types"]
    L --> U["Unit tests"]
    U --> I["Integration tests: Postgres service"]
    I --> E["Eval smoke subset from cache"]
    E --> S["Security tests: ACL + injection subset"]
    S --> R["Post metric diff on PR"]
```
- **Cached LLM responses** keep CI free and deterministic.
