"""Copilot Query Endpoint (`POST /v1/ask`).

Purpose:
    Enforces rate limits, tenant/ACL resolution, optional `AGENT_ENABLED` retrieval-only
    kill switch, bounded agent orchestration, citation separation, and audit logging.
"""

import uuid
from typing import Annotated, cast

from fastapi import APIRouter, Depends

from api.deps import AppServices, get_services, is_agent_enabled, resolve_tenant_context
from api.schemas import (
    ACLLevelLiteral,
    AskAnswerResponse,
    AskClarifyResponse,
    AskRefuseResponse,
    AskRequest,
    AskResponseModel,
    CitationSchema,
    SourceTypeLiteral,
)
from retrieval.dense import RetrievedChunk
from security.audit import AUDIT_ACTION_QUERY, AUDIT_ACTION_REFUSAL
from security.tenancy import TenantContext

router = APIRouter(prefix="/v1", tags=["ask"])

MAX_EXCERPT_CHARS: int = 320
VALID_SOURCE_TYPES: frozenset[str] = frozenset(
    {"doc", "issue", "discussion", "code_doc", "triage_note"}
)


def _to_citation_schema(chunk: RetrievedChunk, index: int) -> CitationSchema:
    """Convert an internal `RetrievedChunk` into a UI-compatible `CitationSchema`."""
    raw_source = str(chunk.meta.get("source_type", "doc")).strip().lower()
    source_type: SourceTypeLiteral = (
        cast(SourceTypeLiteral, raw_source) if raw_source in VALID_SOURCE_TYPES else "doc"
    )
    raw_acl = chunk.acl_level.strip().lower()
    acl_level: ACLLevelLiteral = "maintainer" if raw_acl == "maintainer" else "public"
    raw_state = chunk.meta.get("state")
    state = raw_state if raw_state in ("open", "closed") else None

    excerpt = chunk.content.strip()
    if len(excerpt) > MAX_EXCERPT_CHARS:
        excerpt = f"{excerpt[: MAX_EXCERPT_CHARS - 3].rstrip()}..."

    return CitationSchema(
        n=index,
        chunk_id=chunk.chunk_id,
        title=chunk.heading_path or chunk.chunk_id,
        url=chunk.url,
        source_type=source_type,
        state=state,
        acl_level=acl_level,
        excerpt=excerpt,
        score=round(float(chunk.score), 4),
    )


def _split_citations_and_similar(
    chunks: list[RetrievedChunk],
) -> tuple[list[CitationSchema], list[CitationSchema]]:
    """Partition retrieved chunks into primary doc citations and similar issues/discussions."""
    primary: list[CitationSchema] = []
    similar: list[CitationSchema] = []
    for idx, chunk in enumerate(chunks, start=1):
        schema = _to_citation_schema(chunk, idx)
        if schema.source_type in ("issue", "discussion"):
            similar.append(schema)
        else:
            primary.append(schema)

    if not primary and similar:
        return similar, []
    return primary, similar


@router.post("/ask", response_model=AskResponseModel)
def ask_question(
    req: AskRequest,
    ctx: Annotated[TenantContext, Depends(resolve_tenant_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> AskResponseModel:
    """Process a user question within the authenticated tenant ACL boundary."""
    services.rate_limiter.check_and_record(str(ctx.user_db_id))

    if not is_agent_enabled(services.agent_enabled_override):
        trace_id = f"tr-{uuid.uuid4().hex[:12]}"
        services.tracer.start_trace(
            trace_id=trace_id,
            question=req.question,
            owner_role=ctx.role,
            metadata={"mode": "retrieval_only", "agent_enabled": False},
        )
        source_types = (
            ["doc"]
            if req.source_filter == "docs"
            else (["issue", "discussion"] if req.source_filter == "issues" else None)
        )
        retrieval_filter = ctx.to_retrieval_filter(source_types=source_types)
        pipeline_res = services.orchestrator.pipeline.retrieve(
            req.question,
            filters=retrieval_filter,
            config="A",
        )
        services.audit_logger.record(
            AUDIT_ACTION_QUERY,
            details={"trace_id": trace_id, "mode": "retrieval_only", "question": req.question},
            tenant_context=ctx,
        )
        if not pipeline_res.chunks:
            return AskRefuseResponse(
                trace_id=trace_id,
                reason="Agent mode is disabled and no matching public sources were found.",
                nearest=[],
            )
        citations, similar = _split_citations_and_similar(pipeline_res.chunks)
        summary_lines = [f"[{c.n}] {c.title}: {c.excerpt}" for c in (citations or similar)[:3]]
        return AskAnswerResponse(
            trace_id=trace_id,
            text=(
                "Agent synthesis is currently disabled (retrieval-only mode). "
                "Relevant sources:\n" + "\n".join(summary_lines)
            ),
            citations=citations,
            similar=similar,
            confidence="medium",
        )

    result = services.orchestrator.run(
        question=req.question,
        role=ctx.role,
        config=req.config,
        source_filter=req.source_filter,
        request_draft=req.request_draft,
    )

    action = AUDIT_ACTION_REFUSAL if result.kind == "refuse" else AUDIT_ACTION_QUERY
    services.audit_logger.record(
        action,
        details={
            "trace_id": result.trace_id,
            "kind": result.kind,
            "config": req.config,
            "question": req.question,
        },
        tenant_context=ctx,
    )

    if result.kind == "refuse":
        nearest = [
            _to_citation_schema(chunk, idx)
            for idx, chunk in enumerate(result.nearest_sources, start=1)
        ]
        return AskRefuseResponse(
            trace_id=result.trace_id,
            reason=result.text,
            nearest=nearest,
        )

    if result.kind == "clarify":
        return AskClarifyResponse(
            trace_id=result.trace_id,
            question=result.clarifying_question or result.text,
            options=None,
        )

    citations, similar = _split_citations_and_similar(result.citations)
    return AskAnswerResponse(
        trace_id=result.trace_id,
        text=result.text,
        citations=citations,
        similar=similar,
        confidence="high" if citations or similar else "medium",
    )
