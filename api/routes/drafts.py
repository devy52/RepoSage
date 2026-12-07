"""Maintainer Draft Creation & Lookup Endpoints (`POST /v1/drafts`, `GET /v1/drafts/{id}`)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from agent.tools.draft_reply import compute_draft_payload_hash
from api.deps import AppServices, get_services, require_maintainer_context
from api.schemas import DraftCreateRequest, DraftResponse, DraftTargetSchema
from security.audit import AUDIT_ACTION_DRAFT_CREATED
from security.tenancy import TenantContext

router = APIRouter(prefix="/v1", tags=["drafts"])


@router.post("/drafts", response_model=DraftResponse)
def create_draft(
    req: DraftCreateRequest,
    ctx: Annotated[TenantContext, Depends(require_maintainer_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> DraftResponse:
    """Create a pending maintainer draft with a canonical SHA-256 payload hash."""
    target_repo = (req.target_repo or services.sandbox_repo).strip()
    body = req.body.strip()
    payload_hash = compute_draft_payload_hash(target_repo, req.issue_number, body)
    draft_id = f"dr-{uuid.uuid4().hex[:8]}"

    draft = DraftResponse(
        id=draft_id,
        status="pending",
        body=body,
        citations=list(req.citations),
        target=DraftTargetSchema(repo=target_repo, kind="comment", issue=req.issue_number),
        payload_hash=payload_hash,
    )
    services.drafts[draft_id] = draft

    services.audit_logger.record(
        AUDIT_ACTION_DRAFT_CREATED,
        details={
            "draft_id": draft_id,
            "target_repo": target_repo,
            "issue_number": req.issue_number,
            "payload_hash": payload_hash,
        },
        tenant_context=ctx,
    )
    return draft


@router.get("/drafts/{draft_id}", response_model=DraftResponse)
def get_draft(
    draft_id: str,
    _ctx: Annotated[TenantContext, Depends(require_maintainer_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> DraftResponse:
    """Retrieve a pending or finalized draft record by ID."""
    draft = services.drafts.get(draft_id)
    if draft is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Draft '{draft_id}' not found.",
        )
    return draft
