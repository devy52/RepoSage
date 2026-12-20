"""FastAPI Request and Response Schemas Module.

Purpose:
    Defines strict Pydantic v2 contracts for all `/v1/*` API endpoints and `/healthz`,
    using snake_case attributes in Python with camelCase JSON aliases matching
    `docs/TRD.md`, `docs/UI-SPEC.md`, and `web/lib/types.ts`.

Inputs:
    JSON HTTP request payloads validated at API boundaries.

Outputs:
    Typed response models serialized with camelCase UI keys via Pydantic aliases.

Architecture Fit:
    Located in `api/schemas.py`. Consumed by `api/routes/*` and `api/main.py`.
"""

from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, Field

SourceTypeLiteral = Literal["doc", "issue", "discussion", "code_doc", "triage_note"]
ACLLevelLiteral = Literal["public", "maintainer"]
ConfidenceLiteral = Literal["high", "medium", "low"]
DraftStatusLiteral = Literal["pending", "approved", "rejected", "executed", "failed"]


class HealthResponse(BaseModel):
    """Service liveness and kill-switch status response."""

    status: Literal["ok"] = "ok"
    service: str = "reposage-api"
    writes_enabled: bool
    agent_enabled: bool


class CitationSchema(BaseModel):
    """Source citation chip serialized for the Next.js UI and API clients."""

    n: int = Field(..., ge=1)
    chunk_id: str = Field(
        ...,
        validation_alias=AliasChoices("chunk_id", "chunkId"),
        serialization_alias="chunkId",
    )
    title: str
    url: str = ""
    source_type: SourceTypeLiteral = Field(
        default="doc",
        validation_alias=AliasChoices("source_type", "sourceType"),
        serialization_alias="sourceType",
    )
    state: Literal["open", "closed"] | None = None
    acl_level: ACLLevelLiteral = Field(
        default="public",
        validation_alias=AliasChoices("acl_level", "aclLevel"),
        serialization_alias="aclLevel",
    )
    excerpt: str
    score: float = 0.0


class AskRequest(BaseModel):
    """Incoming copilot query payload for `POST /v1/ask`."""

    question: str = Field(..., min_length=1, max_length=2000)
    source_filter: Literal["both", "docs", "issues"] = "both"
    config: Literal["A", "B", "C", "D", "E"] = "E"
    request_draft: bool = False


class AskAnswerResponse(BaseModel):
    """Cited grounded answer returned by `POST /v1/ask`."""

    kind: Literal["answer"] = "answer"
    trace_id: str = Field(
        ...,
        validation_alias=AliasChoices("trace_id", "traceId"),
        serialization_alias="traceId",
    )
    text: str
    citations: list[CitationSchema] = Field(default_factory=list)
    similar: list[CitationSchema] = Field(default_factory=list)
    confidence: ConfidenceLiteral = "high"


class AskClarifyResponse(BaseModel):
    """Clarification response returned when query intent or evidence is ambiguous."""

    kind: Literal["clarify"] = "clarify"
    trace_id: str = Field(
        ...,
        validation_alias=AliasChoices("trace_id", "traceId"),
        serialization_alias="traceId",
    )
    question: str
    options: list[str] | None = None


class AskRefuseResponse(BaseModel):
    """Fail-closed refusal response with nearest public sources."""

    kind: Literal["refuse"] = "refuse"
    trace_id: str = Field(
        ...,
        validation_alias=AliasChoices("trace_id", "traceId"),
        serialization_alias="traceId",
    )
    reason: str
    nearest: list[CitationSchema] = Field(default_factory=list)


AskResponseModel = AskAnswerResponse | AskClarifyResponse | AskRefuseResponse


class DraftTargetSchema(BaseModel):
    """Target sandbox GitHub repository and issue for a draft comment."""

    repo: str = Field(..., min_length=3)
    kind: Literal["comment"] = "comment"
    issue: int | None = Field(default=None, ge=1)


class DraftCreateRequest(BaseModel):
    """Request payload for creating an approval-gated maintainer draft."""

    body: str = Field(..., min_length=1, max_length=10000)
    citations: list[CitationSchema] = Field(default_factory=list)
    issue_number: int = Field(default=1, ge=1)
    target_repo: str | None = None


class DraftResponse(BaseModel):
    """Maintainer draft record matching `web/lib/types.ts` `Draft` interface."""

    id: str
    status: DraftStatusLiteral
    body: str
    citations: list[CitationSchema] = Field(default_factory=list)
    target: DraftTargetSchema
    tenant_id: str = Field(
        ...,
        validation_alias=AliasChoices("tenant_id", "tenantId"),
        serialization_alias="tenantId",
    )
    payload_hash: str = Field(
        ...,
        validation_alias=AliasChoices("payload_hash", "payloadHash"),
        serialization_alias="payloadHash",
    )
    result_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("result_url", "resultUrl"),
        serialization_alias="resultUrl",
    )
    error_reason: str | None = Field(
        default=None,
        validation_alias=AliasChoices("error_reason", "errorReason"),
        serialization_alias="errorReason",
    )


class ApprovalDecisionRequest(BaseModel):
    """Human approval or rejection payload for `POST /v1/approvals/{id}`."""

    decision: Literal["approved", "rejected"]
    body: str | None = None
    payload_hash: str = Field(..., min_length=1)


class FeedbackRequest(BaseModel):
    """User rating and optional correction for `POST /v1/feedback`."""

    trace_id: str = Field(..., min_length=1)
    rating: Literal["up", "down"]
    correction: str | None = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    """Acknowledgment returned after storing redacted feedback in the audit log."""

    audit_id: str
    trace_id: str
    status: Literal["recorded"] = "recorded"


class TraceSpanSchema(BaseModel):
    """Single sanitized execution span returned by `GET /v1/traces/{id}`."""

    span_id: str
    name: str
    as_type: str
    started_at: str
    duration_ms: float
    status: str
    input_data: dict[str, Any] = Field(default_factory=dict)
    output_data: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraceResponse(BaseModel):
    """Tenant-authorized execution trace payload."""

    trace_id: str
    owner_role: str
    question: str
    started_at: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    spans: list[TraceSpanSchema] = Field(default_factory=list)


class EvalRunSummarySchema(BaseModel):
    """Summary of one ablation configuration loaded from `ablation.json`."""

    config: str
    execution_mode: str
    sample_size: int
    timestamp: str
    summaries: dict[str, dict[str, float | int]] = Field(default_factory=dict)


class EvalRunsResponse(BaseModel):
    """Response returned by `GET /v1/eval/runs`."""

    timestamp: str | None = None
    execution_mode: str | None = None
    sample_size: int = 0
    runs: list[EvalRunSummarySchema] = Field(default_factory=list)
