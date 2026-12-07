"""Tenant-Scoped Execution Trace Endpoint (`GET /v1/traces/{id}`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from api.deps import AppServices, get_services, resolve_tenant_context
from api.schemas import TraceResponse, TraceSpanSchema
from security.tenancy import TenantContext

router = APIRouter(prefix="/v1", tags=["traces"])


@router.get("/traces/{trace_id}", response_model=TraceResponse)
def get_trace(
    trace_id: str,
    ctx: Annotated[TenantContext, Depends(resolve_tenant_context)],
    services: Annotated[AppServices, Depends(get_services)],
) -> TraceResponse:
    """Return a sanitized trace if authorized for the caller's role ACLs."""
    try:
        record = services.tracer.get_trace(trace_id, requester_role=ctx.role)
    except PermissionError as err:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to requested trace.",
        ) from err

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace '{trace_id}' not found.",
        )

    return TraceResponse(
        trace_id=record.trace_id,
        owner_role=record.owner_role,
        question=record.question,
        started_at=record.started_at,
        metadata=record.metadata,
        spans=[
            TraceSpanSchema(
                span_id=sp.span_id,
                name=sp.name,
                as_type=sp.as_type,
                started_at=sp.started_at,
                duration_ms=sp.duration_ms,
                status=sp.status,
                input_data=sp.input_data,
                output_data=sp.output_data,
                metadata=sp.metadata,
            )
            for sp in record.spans
        ],
    )
