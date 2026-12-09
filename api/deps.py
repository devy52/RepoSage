"""API Dependency Injection, Tenant Auth, and Rate-Limiting Module.

Purpose:
    Wires shared `AppServices` (orchestrator, tracer, audit logger, approval store,
    write tool, rate limiter, and draft store) into FastAPI route handlers while
    enforcing fail-closed tenant authentication (`401`/`403`) and per-user rate
    limits (`429`) (TRD.md, GUARDRAILS.md).

Inputs:
    FastAPI `Request` with `X-Tenant` / `X-Role` headers and optional test overrides.

Outputs:
    `AppServices`, `TenantContext`, and kill-switch helpers.

Architecture Fit:
    Located in `api/deps.py`. Imports only `agent`, `security`, and `retrieval`
    (never `sqlalchemy` or `db.models` directly per `CODEBASE_MAP.md`).
"""

import os
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from agent.orchestrator import Orchestrator
from agent.responder import Responder
from agent.sufficiency import SufficiencyChecker
from agent.tools.create_draft_comment import CreateDraftCommentTool, InMemoryApprovalStore
from agent.tools.draft_reply import DEFAULT_SANDBOX_REPO
from agent.tracing import TraceRecorder
from api.schemas import DraftResponse
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.postgres_backend import build_postgres_pipeline, postgres_has_indexed_chunks
from retrieval.rerank import CrossEncoderReranker
from retrieval.sparse import InMemoryBM25Retriever
from security.audit import AuditLogger
from security.tenancy import (
    TenantAccessError,
    TenantContext,
    TenantResolver,
    get_seeded_maintainer_chunks,
)

DEFAULT_RATE_LIMIT_RPM: int = 60
RATE_LIMIT_WINDOW_SECONDS: float = 60.0
DEFAULT_EVAL_REPORT_PATH: Path = Path("evals/reports/ablation.json")
AUTHORIZED_MAINTAINER_ROLES: frozenset[str] = frozenset({"maintainer", "admin"})


def is_agent_enabled(override: bool | None = None) -> bool:
    """Resolve the `AGENT_ENABLED` kill switch (defaults to True)."""
    if override is not None:
        return override
    return os.getenv("AGENT_ENABLED", "true").lower().strip() not in ("0", "false", "no")


class SlidingWindowRateLimiter:
    """Thread-safe in-process per-actor 60-second sliding-window rate limiter."""

    def __init__(self, max_requests_per_minute: int = DEFAULT_RATE_LIMIT_RPM) -> None:
        """Initialize rate limiter with requests-per-minute ceiling."""
        self.max_requests_per_minute = max_requests_per_minute
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, actor_key: str) -> None:
        """Record an incoming request or raise HTTP 429 if limit is exceeded."""
        if self.max_requests_per_minute <= 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exhausted.",
            )

        now = time.monotonic()
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        bucket = self._buckets[actor_key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

        if len(bucket) >= self.max_requests_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded; please retry shortly.",
            )

        bucket.append(now)


def _default_offline_corpus() -> list[RetrievedChunk]:
    """Return representative FastAPI public docs/issues + seeded maintainer triage notes."""
    public_chunks = [
        RetrievedChunk(
            chunk_id="chunk-path-params",
            document_id="doc-path-params",
            content=(
                "You can declare path parameters or variables in FastAPI using standard Python "
                "format string syntax and type annotations. FastAPI parses and validates values "
                "automatically and generates OpenAPI schemas."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Path Parameters",
            url="https://fastapi.tiangolo.com/tutorial/path-params/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/path-params/",
                "heading_path": "Tutorial > Path Parameters",
            },
        ),
        RetrievedChunk(
            chunk_id="chunk-response-model",
            document_id="doc-response-model",
            content=(
                "Declare response_model on your FastAPI path operation decorator to validate "
                "return values, serialize output data, and filter fields from the JSON schema."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Response Model",
            url="https://fastapi.tiangolo.com/tutorial/response-model/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/response-model/",
                "heading_path": "Tutorial > Response Model",
            },
        ),
        RetrievedChunk(
            chunk_id="chunk-dependencies",
            document_id="doc-dependencies",
            content=(
                "Use Depends() in FastAPI route parameters to declare shared dependencies. "
                "Sub-dependencies are cached within the same request by default unless "
                "use_cache=False is passed."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Dependencies",
            url="https://fastapi.tiangolo.com/tutorial/dependencies/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
                "heading_path": "Tutorial > Dependencies",
            },
        ),
        RetrievedChunk(
            chunk_id="issue-1234",
            document_id="doc-issue-1234",
            content=(
                "Issue #1234: When returning an ORM model with response_model in Pydantic v2, "
                "configure model_config = ConfigDict(from_attributes=True) to avoid "
                "ResponseValidationError."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Issues > #1234 ORM Response Validation",
            url="https://github.com/fastapi/fastapi/issues/1234",
            meta={
                "source_type": "issue",
                "state": "closed",
                "url": "https://github.com/fastapi/fastapi/issues/1234",
                "heading_path": "Issues > #1234 ORM Response Validation",
            },
        ),
    ]
    return public_chunks + get_seeded_maintainer_chunks()


class _OfflineBM25SearchBackend:
    """Offline BM25 search backend scaling positive BM25 scores for fast API boot."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._bm25 = InMemoryBM25Retriever(chunks)

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        matches = self._bm25.search(query, filters=filters, top_k=top_k)
        return [
            RetrievedChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                content=chunk.content,
                score=min(0.95, 0.65 + (chunk.score / 10.0)),
                acl_level=chunk.acl_level,
                heading_path=chunk.heading_path,
                url=chunk.url,
                meta=chunk.meta,
            )
            for chunk in matches
        ]


DEFAULT_FALLBACK_SNIPPET_CHARS: int = 400
_SOURCE_BLOCK_PATTERN = re.compile(r'<source id="([^"]+)">(.*?)</source>', re.DOTALL)


def _default_offline_answer(system_prompt: str, user_prompt: str) -> str:
    """Deterministic grounded answer helper when running API without live LLM credentials."""
    del system_prompt
    match = _SOURCE_BLOCK_PATTERN.search(user_prompt)
    if match:
        chunk_id = match.group(1).strip()
        body_lines = match.group(2).strip().splitlines()
        if body_lines and body_lines[0].startswith("Heading:"):
            body_lines = body_lines[1:]
        snippet = " ".join(line.strip() for line in body_lines if line.strip())
        if len(snippet) > DEFAULT_FALLBACK_SNIPPET_CHARS:
            snippet = f"{snippet[: DEFAULT_FALLBACK_SNIPPET_CHARS - 3].rstrip()}..."
        if snippet:
            return f"Based on FastAPI sources [{chunk_id}]: {snippet}"
    return "I do not have sufficient information in the retrieved sources to answer."


@dataclass
class AppServices:
    """Container of core RepoSage runtime services shared via FastAPI `app.state`."""

    tenant_resolver: TenantResolver
    audit_logger: AuditLogger
    tracer: TraceRecorder
    orchestrator: Orchestrator
    approval_store: InMemoryApprovalStore
    write_tool: CreateDraftCommentTool
    rate_limiter: SlidingWindowRateLimiter
    drafts: dict[str, DraftResponse] = field(default_factory=dict)
    sandbox_repo: str = DEFAULT_SANDBOX_REPO
    eval_report_path: Path = DEFAULT_EVAL_REPORT_PATH
    agent_enabled_override: bool | None = None
    retrieval_backend: str = "offline"


def _resolve_retrieval_mode(explicit_backend: str | None) -> str:
    """Resolve retrieval backend mode (`auto`, `postgres`, or `offline`)."""
    raw = explicit_backend or os.getenv("REPOSAGE_RETRIEVAL_BACKEND")
    if raw is None or not raw.strip():
        return "offline" if os.getenv("PYTEST_CURRENT_TEST") else "auto"
    mode = raw.strip().lower()
    if mode not in {"auto", "postgres", "offline"}:
        raise ValueError(
            f"Unsupported retrieval backend '{raw}'. Expected 'auto', 'postgres', or 'offline'."
        )
    return mode


def build_default_services(
    *,
    orchestrator: Orchestrator | None = None,
    tracer: TraceRecorder | None = None,
    audit_logger: AuditLogger | None = None,
    approval_store: InMemoryApprovalStore | None = None,
    write_tool: CreateDraftCommentTool | None = None,
    sandbox_repo: str | None = None,
    writes_enabled: bool | None = None,
    agent_enabled: bool | None = None,
    rate_limit_rpm: int = DEFAULT_RATE_LIMIT_RPM,
    eval_report_path: Path | str = DEFAULT_EVAL_REPORT_PATH,
    retrieval_backend: str | None = None,
) -> AppServices:
    """Build Postgres-backed or offline-safe `AppServices` for FastAPI."""
    resolved_tracer = tracer or TraceRecorder(auto_init_langfuse=False)
    resolved_audit = audit_logger or AuditLogger()
    resolved_store = approval_store or InMemoryApprovalStore()
    resolved_repo = (
        sandbox_repo
        or os.getenv("GITHUB_SANDBOX_REPO", DEFAULT_SANDBOX_REPO).strip()
        or DEFAULT_SANDBOX_REPO
    )
    requested_mode = _resolve_retrieval_mode(retrieval_backend)
    active_backend = "custom"

    if orchestrator is None:
        use_postgres = requested_mode == "postgres" or (
            requested_mode == "auto" and postgres_has_indexed_chunks()
        )
        if use_postgres:
            pipeline = build_postgres_pipeline()
            active_backend = "postgres"
        else:
            corpus = _default_offline_corpus()
            backend = _OfflineBM25SearchBackend(corpus)
            reranker = CrossEncoderReranker(
                scorer_fn=lambda _q, docs: [
                    max(0.7, 0.92 - 0.05 * idx) for idx, _ in enumerate(docs)
                ]
            )
            pipeline = RetrievalPipeline(
                dense_retriever=backend,
                sparse_retriever=backend,
                reranker=reranker,
            )
            active_backend = "offline"

        resolved_orchestrator = Orchestrator(
            pipeline=pipeline,
            responder=Responder(generator_fn=_default_offline_answer),
            sufficiency_checker=SufficiencyChecker(score_threshold=0.65, llm_verification=False),
            tracer=resolved_tracer,
        )
    else:
        resolved_orchestrator = orchestrator

    resolved_write_tool = write_tool or CreateDraftCommentTool(
        approval_store=resolved_store,
        sandbox_repo=resolved_repo,
        writes_enabled=writes_enabled,
    )

    return AppServices(
        tenant_resolver=TenantResolver(),
        audit_logger=resolved_audit,
        tracer=resolved_tracer,
        orchestrator=resolved_orchestrator,
        approval_store=resolved_store,
        write_tool=resolved_write_tool,
        rate_limiter=SlidingWindowRateLimiter(max_requests_per_minute=rate_limit_rpm),
        sandbox_repo=resolved_repo,
        eval_report_path=Path(eval_report_path),
        agent_enabled_override=agent_enabled,
        retrieval_backend=active_backend,
    )


def get_services(request: Request) -> AppServices:
    """Retrieve initialized `AppServices` from FastAPI application state."""
    return request.app.state.services  # type: ignore[no-any-return]


def resolve_tenant_context(
    request: Request,
    services: Annotated[AppServices, Depends(get_services)],
) -> TenantContext:
    """Resolve `X-Tenant` / `X-Role` headers into a verified `TenantContext` (`401`/`403`)."""
    raw_tenant = request.headers.get("X-Tenant")
    if raw_tenant is None or not raw_tenant.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing required X-Tenant header.",
        )

    try:
        return services.tenant_resolver.resolve_from_headers(request.headers)
    except TenantAccessError as err:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(err),
        ) from err


def require_maintainer_context(
    ctx: Annotated[TenantContext, Depends(resolve_tenant_context)],
) -> TenantContext:
    """Restrict access to `maintainer` and `admin` roles (`403` otherwise)."""
    if ctx.role not in AUTHORIZED_MAINTAINER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maintainer or admin role is required for this endpoint.",
        )
    return ctx
