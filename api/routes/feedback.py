"""Feedback Submission Endpoint (`POST /v1/feedback`)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from api.deps import AppServices, get_services, resolve_tenant_context
from api.schemas import FeedbackRequest, FeedbackResponse
from security.tenancy import TenantContext

router = APIRouter(prefix="/v1", tags=["feedback"])


@router.post("/feedback", response_model=FeedbackResponse)
def submit_feedback(
    req: FeedbackRequest,
    ctx: Annotated[TenantContext, Depends(resolve_tenant_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> FeedbackResponse:
    """Record thumbs rating and optional user correction in the redacted audit log."""
    entry = services.audit_logger.record(
        "feedback",
        details={
            "trace_id": req.trace_id,
            "rating": req.rating,
            "correction": req.correction or "",
        },
        tenant_context=ctx,
    )
    return FeedbackResponse(audit_id=str(entry.id), trace_id=req.trace_id)
