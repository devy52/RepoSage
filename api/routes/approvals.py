"""Human Approval & Sandbox Write Endpoint (`POST /v1/approvals/{id}`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from agent.responder import Responder
from agent.tools.create_draft_comment import (
    ApprovalRequiredError,
    CreateDraftCommentInput,
    PayloadTamperedError,
    SandboxScopeError,
    WritesDisabledError,
)
from agent.tools.draft_reply import (
    canonicalize_cited_chunk_ids,
    canonicalize_draft_body,
    compute_draft_payload_hash,
)
from api.deps import AppServices, get_services, require_maintainer_context
from api.schemas import ApprovalDecisionRequest, DraftResponse
from security.audit import AUDIT_ACTION_APPROVAL_DECISION, AUDIT_ACTION_EXTERNAL_WRITE
from security.tenancy import TenantContext

router = APIRouter(prefix="/v1", tags=["approvals"])
_CITATION_VALIDATOR = Responder()


@router.post("/approvals/{draft_id}", response_model=DraftResponse)
def submit_approval(
    draft_id: str,
    req: ApprovalDecisionRequest,
    ctx: Annotated[TenantContext, Depends(require_maintainer_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> DraftResponse:
    """Record a human approval/rejection decision and trigger sandbox write if approved."""
    draft = services.drafts.get(draft_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Draft '{draft_id}' not found.",
        )

    if draft.tenant_id != ctx.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-tenant draft approval denied.",
        )

    if draft.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Draft '{draft_id}' is already finalized with status '{draft.status}'.",
        )

    effective_body = canonicalize_draft_body(req.body if req.body is not None else draft.body)
    cited_chunk_ids = canonicalize_cited_chunk_ids([c.chunk_id for c in draft.citations])
    expected_hash = compute_draft_payload_hash(
        draft.target.repo,
        draft.target.issue,
        effective_body,
        tenant_id=draft.tenant_id,
        cited_chunk_ids=cited_chunk_ids,
    )
    if req.payload_hash != expected_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payload hash mismatch; draft payload does not match approved hash.",
        )

    if req.decision == "approved":
        allowed_chunk_ids = {c.chunk_id for c in draft.citations}
        is_valid, _cited_ids, invalid_ids = _CITATION_VALIDATOR.validate_citations(
            effective_body,
            allowed_chunk_ids,
        )
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Approved draft body contains invalid citations not in evidence: {invalid_ids}"
                ),
            )

    services.approval_store.record_approval(
        tool_call_id=draft.id,
        approved_by=str(ctx.user_db_id),
        approver_role=ctx.role,
        decision=req.decision,
        approved_payload_hash=req.payload_hash,
    )
    services.audit_logger.record(
        AUDIT_ACTION_APPROVAL_DECISION,
        details={
            "draft_id": draft.id,
            "tenant_id": draft.tenant_id,
            "cited_chunk_ids": cited_chunk_ids,
            "decision": req.decision,
            "payload_hash": req.payload_hash,
        },
        tenant_context=ctx,
    )

    if req.decision == "rejected":
        rejected = draft.model_copy(
            update={
                "status": "rejected",
                "body": effective_body,
                "payload_hash": expected_hash,
            }
        )
        services.drafts[draft_id] = rejected
        return rejected

    issue_number = draft.target.issue or 1
    try:
        output = services.write_tool.run(
            CreateDraftCommentInput(
                tool_call_id=draft.id,
                target_repo=draft.target.repo,
                issue_number=issue_number,
                body=effective_body,
                tenant_id=draft.tenant_id,
                cited_chunk_ids=cited_chunk_ids,
            )
        )
    except PayloadTamperedError as err:
        failed = draft.model_copy(update={"status": "failed", "error_reason": str(err)})
        services.drafts[draft_id] = failed
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    except (WritesDisabledError, SandboxScopeError, ApprovalRequiredError) as err:
        failed = draft.model_copy(update={"status": "failed", "error_reason": str(err)})
        services.drafts[draft_id] = failed
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(err)) from err

    executed = draft.model_copy(
        update={
            "status": "executed",
            "body": effective_body,
            "payload_hash": output.payload_hash,
            "result_url": output.comment_url,
            "error_reason": None,
        }
    )
    services.drafts[draft_id] = executed

    services.audit_logger.record(
        AUDIT_ACTION_EXTERNAL_WRITE,
        details={
            "draft_id": draft.id,
            "tenant_id": draft.tenant_id,
            "cited_chunk_ids": cited_chunk_ids,
            "target_repo": draft.target.repo,
            "issue_number": issue_number,
            "comment_url": output.comment_url,
            "payload_hash": output.payload_hash,
        },
        tenant_context=ctx,
    )
    return executed
