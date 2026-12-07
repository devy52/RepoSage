"""RepoSage FastAPI Application Entrypoint.

Purpose:
    Builds the FastAPI application with CORS configuration, `/healthz` liveness
    probe, kill-switch status reporting, and all `/v1/*` API routers.
"""

import os
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent.tools.create_draft_comment import is_writes_enabled
from api.deps import AppServices, build_default_services, get_services, is_agent_enabled
from api.routes import approvals, ask, drafts, feedback, traces
from api.routes import eval as eval_routes
from api.schemas import HealthResponse


def create_app(services: AppServices | None = None) -> FastAPI:
    """Construct and configure a FastAPI application instance."""
    resolved_services = services or build_default_services()
    app = FastAPI(
        title="RepoSage API",
        version="0.1.0",
        description="Cited-RAG and bounded-agent copilot backend for FastAPI",
    )
    app.state.services = resolved_services

    allowed_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    extra_origin = os.getenv("NEXT_PUBLIC_APP_URL", "").strip()
    if extra_origin and extra_origin not in allowed_origins:
        allowed_origins.append(extra_origin)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz", response_model=HealthResponse, tags=["health"])
    def healthz(svc: Annotated[AppServices, Depends(get_services)]) -> HealthResponse:
        return HealthResponse(
            status="ok",
            service="reposage-api",
            writes_enabled=is_writes_enabled(svc.write_tool.writes_enabled),
            agent_enabled=is_agent_enabled(svc.agent_enabled_override),
        )

    app.include_router(ask.router)
    app.include_router(drafts.router)
    app.include_router(approvals.router)
    app.include_router(feedback.router)
    app.include_router(traces.router)
    app.include_router(eval_routes.router)

    return app


app: FastAPI = create_app()
