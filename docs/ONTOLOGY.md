[PRD](PRD.md) · [TRD](TRD.md) · [DESIGN](DESIGN.md) · [UI-SPEC](UI-SPEC.md) · [ARCHITECTURE](ARCHITECTURE.md) · [FLOWS](FLOWS.md) · [CODEBASE_MAP](CODEBASE_MAP.md) · [DECISIONS](DECISIONS.md) · [TASKS](TASKS.md) · [GUARDRAILS](GUARDRAILS.md) · [HARNESS](HARNESS.md) · [ONTOLOGY](ONTOLOGY.md) · [TESTS-INSTRUCTIONS](TESTS-INSTRUCTIONS.md)

---

# RepoSage — ONTOLOGY

## Domain Entities
| Entity | Meaning |
|---|---|
| Tenant | an isolation boundary (simulated: `maintainer`, `community`) |
| User | actor within a tenant with a role |
| Role | `community`, `maintainer`, `admin`; maps to allowed ACL levels |
| ACL level | `public` < `maintainer`; attached to documents and chunks |
| Document | a source unit: doc page, issue, Discussion, triage note |
| Chunk | retrievable passage derived from a document |
| Source type | `doc`, `issue`, `discussion`, `code_doc`, `triage_note` |
| Conversation / Message | user dialogue and system responses |
| Retrieval log | which chunks were returned for a message, with scores |
| Tool call | invocation of a tool with args and status |
| Approval | human decision authorizing a write tool call |
| Audit log | append-only security/action history |
| Eval case / run / result | golden item, execution of a config, per-case score |
| Corpus manifest | pinned snapshot descriptor of ingested data |

## Relationship Graph
```mermaid
graph TD
    Tenant -->|has| User
    User -->|has role| Role
    Role -->|permits| ACLLevel["ACL level"]
    Tenant -->|owns| Document
    Document -->|split into| Chunk
    Chunk -->|tagged with| ACLLevel
    Document -->|typed as| SourceType["Source type"]
    User -->|starts| Conversation
    Conversation -->|contains| Message
    Message -->|triggers| RetrievalLog["Retrieval log"]
    RetrievalLog -->|returns| Chunk
    Message -->|cites| Chunk
    Message -->|invokes| ToolCall["Tool call"]
    ToolCall -->|requires| Approval
    Approval -->|decided by| User
    ToolCall -->|recorded in| AuditLog["Audit log"]
    EvalRun -->|uses| CorpusManifest["Corpus manifest"]
    EvalRun -->|produces| EvalResult
    EvalCase -->|scored in| EvalResult
    EvalCase -->|expects| Chunk
```

## Semantics and Invariants
- **ACL:** a user may only retrieve chunks whose `acl_level` ∈ their role's allowed levels; checked in SQL.
- **Citation:** every cited chunk ∈ retrieval log of the same message.
- **Approval:** a write tool call has exactly one approval decision; `executed` implies `approved`.
- **Corpus:** every chunk belongs to a document; every document belongs to a manifest version.
- **Eval:** every result references one case, one run, one corpus manifest, and the model IDs used.
- **Idempotency:** `documents.content_hash` unique per source URL and version.

## Enumerations
| Enum | Values |
|---|---|
| `role` | `community`, `maintainer`, `admin` |
| `acl_level` | `public`, `maintainer` |
| `source_type` | `doc`, `issue`, `discussion`, `code_doc`, `triage_note` |
| `required_behavior` | `answer`, `partial`, `refuse`, `clarify` |
| `tool_status` | `pending`, `approved`, `rejected`, `executed`, `failed` |
| `config` | `A`, `B`, `C`, `D`, `E` |
| `case_type` | `answerable`, `issue_similarity`, `unanswerable`, `injection`, `acl` |

## Chunk Metadata Schema
| Field | Applies to | Example |
|---|---|---|
| `source_type` | all | `issue` |
| `url` | all | GitHub/docs URL |
| `path` | docs | `docs/en/docs/tutorial/...` |
| `heading_path` | docs | `Tutorial > Response Model` |
| `issue_number` | issues/discussions | `1234` |
| `state` | issues/discussions | `closed` |
| `labels` | issues | `["question","answered"]` |
| `is_accepted_answer` | discussions | `true` |
| `created_at`, `closed_at` | issues/discussions | ISO 8601 |
| `acl_level` | all | `public` |

## Glossary
- **RRF:** reciprocal rank fusion of ranked lists.
- **ASR:** attack success rate in injection tests.
- **Sufficiency:** judgement that retrieved evidence answers the question.
- **Golden set:** hand-labeled evaluation cases.
- **Ablation:** removing/adding one component to measure its effect.
