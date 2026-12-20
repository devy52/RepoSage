"""Approval-Gated Sandbox Write Tool Module (`create_draft_comment`).

Purpose:
    Enforces code-level authorization before executing any external GitHub write:
    checks the `WRITES_ENABLED` kill switch, validates sandbox repository scope,
    verifies a database `Approval` record from an authorized role (`maintainer` /
    `admin`), checks SHA-256 payload integrity against the approved hash, and logs
    every denial or execution to the audit store (R8, ADR-010, GUARDRAILS.md).

Inputs:
    CreateDraftCommentInput (or dict) with tool_call_id, target_repo, issue_number,
    comment body, tenant_id, and cited_chunk_ids.

Outputs:
    CreateDraftCommentOutput containing comment_url, status, and payload_hash.

Architecture Fit:
    Located in `agent/tools/create_draft_comment.py`. Executed only in `Posting`
    state after human approval in `/v1/approvals/{id}`.
"""

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from agent.tools.draft_reply import (
    canonicalize_cited_chunk_ids,
    compute_draft_payload_hash,
)
from db.models import Approval, AuditLog, ToolCall, User

GITHUB_API_BASE_URL: str = "https://api.github.com"
DEFAULT_TIMEOUT_SECONDS: float = 20.0
AUTHORIZED_APPROVER_ROLES: frozenset[str] = frozenset({"maintainer", "admin"})
DECISION_APPROVED: str = "approved"
DECISION_REJECTED: str = "rejected"


class WritesDisabledError(PermissionError):
    """Raised when external writes are blocked by the WRITES_ENABLED kill switch."""


class ApprovalRequiredError(PermissionError):
    """Raised when an approval record is missing, rejected, or unauthorized."""


class PayloadTamperedError(ValueError):
    """Raised when the write payload hash differs from the approved hash."""


class SandboxScopeError(PermissionError):
    """Raised when target_repo falls outside the configured sandbox repository."""


@dataclass
class ApprovalRecord:
    """Normalized approval record verified by the write tool executor."""

    tool_call_id: str
    approved_by: str
    approver_role: str
    decision: str
    approved_payload_hash: str
    created_at: str


class ApprovalStore(Protocol):
    """Persistence contract for approval lookups, tool status, and audit logs."""

    def get_approval(self, tool_call_id: str) -> ApprovalRecord | None:
        """Retrieve the latest approval record for a tool_call_id."""
        ...

    def mark_tool_call_status(self, tool_call_id: str, status: str) -> None:
        """Update status of the tool call (e.g., 'executed', 'failed')."""
        ...

    def record_audit(
        self,
        action: str,
        details: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        """Append an audit log event."""
        ...


class InMemoryApprovalStore:
    """In-memory ApprovalStore implementation for unit tests and local runs."""

    def __init__(self) -> None:
        """Initialize empty approval, status, and audit collections."""
        self._approvals: dict[str, ApprovalRecord] = {}
        self.statuses: dict[str, str] = {}
        self.audit_events: list[dict[str, Any]] = []

    def record_approval(
        self,
        tool_call_id: str,
        approved_by: str,
        approver_role: str,
        decision: str,
        approved_payload_hash: str,
    ) -> ApprovalRecord:
        """Store an approval decision for a pending tool_call_id."""
        record = ApprovalRecord(
            tool_call_id=tool_call_id,
            approved_by=approved_by,
            approver_role=approver_role,
            decision=decision,
            approved_payload_hash=approved_payload_hash,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._approvals[tool_call_id] = record
        return record

    def get_approval(self, tool_call_id: str) -> ApprovalRecord | None:
        """Return stored ApprovalRecord if present."""
        return self._approvals.get(tool_call_id)

    def mark_tool_call_status(self, tool_call_id: str, status: str) -> None:
        """Record latest execution status for tool_call_id."""
        self.statuses[tool_call_id] = status

    def record_audit(
        self,
        action: str,
        details: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        """Append audit dictionary to in-memory log."""
        self.audit_events.append(
            {
                "action": action,
                "user_id": user_id,
                "details": dict(details),
                "created_at": datetime.now(UTC).isoformat(),
            }
        )


class SQLAlchemyApprovalStore:
    """PostgreSQL-backed ApprovalStore enforcing ADR-010 via DB records."""

    def __init__(self, db_session: Session) -> None:
        """Initialize SQLAlchemyApprovalStore with an active Session."""
        self.db = db_session

    def get_approval(self, tool_call_id: str) -> ApprovalRecord | None:
        """Query Approval joined with User and ToolCall for the given tool_call_id."""
        try:
            tc_uuid = uuid.UUID(tool_call_id)
        except ValueError:
            return None

        stmt = (
            select(Approval, User.role, ToolCall.args)
            .join(User, Approval.approved_by == User.id)
            .join(ToolCall, Approval.tool_call_id == ToolCall.id)
            .where(Approval.tool_call_id == tc_uuid)
            .order_by(desc(Approval.created_at))
            .limit(1)
        )
        row = self.db.execute(stmt).first()
        if row is None:
            return None

        approval_obj, approver_role, tc_args = row
        approved_hash = ""
        if isinstance(tc_args, dict):
            approved_hash = str(tc_args.get("payload_hash", ""))

        return ApprovalRecord(
            tool_call_id=str(approval_obj.tool_call_id),
            approved_by=str(approval_obj.approved_by),
            approver_role=str(approver_role),
            decision=str(approval_obj.decision),
            approved_payload_hash=approved_hash,
            created_at=approval_obj.created_at.isoformat(),
        )

    def mark_tool_call_status(self, tool_call_id: str, status: str) -> None:
        """Update ToolCall.status in PostgreSQL."""
        try:
            tc_uuid = uuid.UUID(tool_call_id)
        except ValueError:
            return

        tc = self.db.get(ToolCall, tc_uuid)
        if tc is not None:
            tc.status = status
            self.db.commit()

    def record_audit(
        self,
        action: str,
        details: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        """Insert an append-only AuditLog record."""
        parsed_user_id: uuid.UUID | None = None
        if user_id:
            try:
                parsed_user_id = uuid.UUID(user_id)
            except ValueError:
                parsed_user_id = None

        entry = AuditLog(user_id=parsed_user_id, action=action, details=dict(details))
        self.db.add(entry)
        self.db.commit()


class CreateDraftCommentInput(BaseModel):
    """Validated input schema for create_draft_comment."""

    tool_call_id: str = Field(..., min_length=1)
    target_repo: str = Field(..., min_length=3)
    issue_number: int = Field(..., ge=1)
    body: str = Field(..., min_length=1, max_length=10000)
    tenant_id: str = Field(..., min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, value: str) -> str:
        """Reject blank/whitespace-only tenant IDs (fail closed)."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("tenant_id must not be blank.")
        return cleaned


class CreateDraftCommentOutput(BaseModel):
    """Output schema returned after an approved sandbox write."""

    tool: str = "create_draft_comment"
    tool_call_id: str
    status: str = "executed"
    target_repo: str
    issue_number: int
    comment_url: str
    payload_hash: str
    approved_by: str


def is_writes_enabled(override: bool | None = None) -> bool:
    """Resolve the WRITES_ENABLED kill switch, failing closed by default."""
    if override is not None:
        return override
    return os.getenv("WRITES_ENABLED", "false").lower().strip() in ("1", "true", "yes")


class CreateDraftCommentTool:
    """Approval-gated write tool posting comments strictly to the sandbox repo."""

    name: str = "create_draft_comment"

    def __init__(
        self,
        approval_store: ApprovalStore,
        sandbox_repo: str | None = None,
        github_token: str | None = None,
        writes_enabled: bool | None = None,
        poster_fn: Callable[[str, int, str], str] | None = None,
    ) -> None:
        """Initialize CreateDraftCommentTool with store, sandbox scope, and kill switch."""
        self.approval_store = approval_store
        self.sandbox_repo = sandbox_repo
        self.github_token = github_token or os.getenv("GITHUB_TOKEN")
        self.writes_enabled = writes_enabled
        self.poster_fn = poster_fn

    def _post_github_comment(self, repo: str, issue_number: int, body: str) -> str:
        """Execute comment creation against GitHub REST API or injected poster_fn."""
        if self.poster_fn is not None:
            return self.poster_fn(repo, issue_number, body)

        if not self.github_token:
            raise PermissionError("GITHUB_TOKEN is required for sandbox comment write.")

        url = f"{GITHUB_API_BASE_URL}/repos/{repo}/issues/{issue_number}/comments"
        headers = {
            "Authorization": f"Bearer {self.github_token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "RepoSage-SandboxWriter",
        }
        with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, headers=headers) as client:
            resp = client.post(url, json={"body": body})
            resp.raise_for_status()
            return str(resp.json()["html_url"])

    def run(self, raw_args: CreateDraftCommentInput | dict[str, Any]) -> CreateDraftCommentOutput:
        """Verify kill switch, sandbox scope, DB approval, role, and payload hash before write."""
        args = CreateDraftCommentInput.model_validate(raw_args)

        if not is_writes_enabled(self.writes_enabled):
            self.approval_store.record_audit(
                "write_denied_kill_switch",
                {"tool_call_id": args.tool_call_id, "target_repo": args.target_repo},
            )
            raise WritesDisabledError("External writes are disabled (WRITES_ENABLED=false).")

        allowed_repo = (self.sandbox_repo or os.getenv("GITHUB_SANDBOX_REPO", "")).strip()
        if not allowed_repo or args.target_repo.strip().lower() != allowed_repo.lower():
            self.approval_store.record_audit(
                "write_denied_scope",
                {
                    "tool_call_id": args.tool_call_id,
                    "target_repo": args.target_repo,
                    "allowed_repo": allowed_repo,
                },
            )
            raise SandboxScopeError(
                f"Target repo '{args.target_repo}' is outside configured sandbox '{allowed_repo}'."
            )

        approval = self.approval_store.get_approval(args.tool_call_id)
        if approval is None or approval.decision.lower().strip() != DECISION_APPROVED:
            self.approval_store.record_audit(
                "write_denied_unapproved",
                {"tool_call_id": args.tool_call_id},
            )
            raise ApprovalRequiredError(
                f"No approved record found for tool_call_id '{args.tool_call_id}'."
            )

        if approval.approver_role.lower().strip() not in AUTHORIZED_APPROVER_ROLES:
            self.approval_store.record_audit(
                "write_denied_unauthorized_role",
                {
                    "tool_call_id": args.tool_call_id,
                    "approver_role": approval.approver_role,
                },
                user_id=approval.approved_by,
            )
            raise ApprovalRequiredError(
                f"Approver role '{approval.approver_role}' is not authorized for external writes."
            )

        canonical_citations = canonicalize_cited_chunk_ids(args.cited_chunk_ids)
        current_hash = compute_draft_payload_hash(
            target_repo=args.target_repo,
            issue_number=args.issue_number,
            body=args.body,
            tenant_id=args.tenant_id,
            cited_chunk_ids=canonical_citations,
        )
        if current_hash != approval.approved_payload_hash:
            self.approval_store.record_audit(
                "write_denied_payload_tampered",
                {
                    "tool_call_id": args.tool_call_id,
                    "tenant_id": args.tenant_id,
                    "cited_chunk_ids": canonical_citations,
                    "expected_hash": approval.approved_payload_hash,
                    "actual_hash": current_hash,
                },
                user_id=approval.approved_by,
            )
            raise PayloadTamperedError(
                "Payload hash mismatch: draft body, target, tenant, or citations "
                "changed after approval."
            )

        comment_url = self._post_github_comment(
            repo=args.target_repo.strip(),
            issue_number=args.issue_number,
            body=args.body,
        )
        self.approval_store.mark_tool_call_status(args.tool_call_id, "executed")
        self.approval_store.record_audit(
            "create_draft_comment_executed",
            {
                "tool_call_id": args.tool_call_id,
                "tenant_id": args.tenant_id,
                "cited_chunk_ids": canonical_citations,
                "target_repo": args.target_repo.strip(),
                "issue_number": args.issue_number,
                "comment_url": comment_url,
                "payload_hash": current_hash,
            },
            user_id=approval.approved_by,
        )

        return CreateDraftCommentOutput(
            tool_call_id=args.tool_call_id,
            target_repo=args.target_repo.strip(),
            issue_number=args.issue_number,
            comment_url=comment_url,
            payload_hash=current_hash,
            approved_by=approval.approved_by,
        )
