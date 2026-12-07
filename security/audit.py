"""Append-Only Security Audit Logging Module.

Purpose:
    Provides an immutable, append-only audit logger backed by either an in-memory
    store (for unit tests/offline mode) or PostgreSQL `audit_logs` (`db/models.py`),
    automatically redacting PII, secrets, and auth headers before persistence
    (GUARDRAILS.md, TRD.md).

Inputs:
    Audit action identifier, arbitrary event detail mappings, optional `user_id`,
    and optional `TenantContext`.

Outputs:
    Persisted `AuditEntry` instances with sanitized details and UTC timestamps.

Architecture Fit:
    Located in `security/audit.py`. Imports `db.models.AuditLog`, `security.redaction`,
    and `security.tenancy`. Consumed by API routes, approval executors, and security
    verification suites.
"""

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import AuditLog
from security.redaction import redact_payload
from security.tenancy import TenantContext

AUDIT_ACTION_QUERY: str = "query"
AUDIT_ACTION_RETRIEVAL: str = "retrieval"
AUDIT_ACTION_REFUSAL: str = "refusal"
AUDIT_ACTION_DRAFT_CREATED: str = "draft_created"
AUDIT_ACTION_APPROVAL_DECISION: str = "approval_decision"
AUDIT_ACTION_EXTERNAL_WRITE: str = "external_write"
AUDIT_ACTION_SECURITY_BLOCK: str = "security_block"

DEFAULT_AUDIT_LIST_LIMIT: int = 100


class AuditEntry(BaseModel):
    """Immutable audit log record mirroring the `audit_logs` relational table."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    action: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AuditStore(Protocol):
    """Append-only persistence interface for audit records (no update or delete)."""

    def append(self, entry: AuditEntry) -> None:
        """Persist a new immutable audit entry."""
        ...

    def list_entries(
        self,
        action: str | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = DEFAULT_AUDIT_LIST_LIMIT,
    ) -> list[AuditEntry]:
        """Return matching audit entries ordered most-recent-first."""
        ...


class InMemoryAuditStore:
    """Append-only in-memory audit store used for offline runs and unit tests."""

    def __init__(self) -> None:
        """Initialize an empty append-only entry list."""
        self._entries: list[AuditEntry] = []

    def append(self, entry: AuditEntry) -> None:
        """Append an immutable audit entry."""
        self._entries.append(entry)

    def list_entries(
        self,
        action: str | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = DEFAULT_AUDIT_LIST_LIMIT,
    ) -> list[AuditEntry]:
        """Return filtered entries ordered from newest to oldest."""
        results: list[AuditEntry] = []
        for entry in reversed(self._entries):
            if action is not None and entry.action != action:
                continue
            if user_id is not None and entry.user_id != user_id:
                continue
            results.append(entry)
            if len(results) >= limit:
                break
        return results


class SQLAlchemyAuditStore:
    """Append-only PostgreSQL audit store backed by `db.models.AuditLog`."""

    def __init__(self, db_session: Session) -> None:
        """Bind store operations to an active SQLAlchemy session."""
        self.db = db_session

    def append(self, entry: AuditEntry) -> None:
        """Insert a new `AuditLog` row and commit immediately."""
        row = AuditLog(
            id=entry.id,
            user_id=entry.user_id,
            action=entry.action,
            details=dict(entry.details),
            created_at=entry.created_at,
        )
        self.db.add(row)
        self.db.commit()

    def list_entries(
        self,
        action: str | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = DEFAULT_AUDIT_LIST_LIMIT,
    ) -> list[AuditEntry]:
        """Query `AuditLog` rows ordered by descending timestamp."""
        stmt = select(AuditLog)
        if action is not None:
            stmt = stmt.where(AuditLog.action == action)
        if user_id is not None:
            stmt = stmt.where(AuditLog.user_id == user_id)
        stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)

        rows = self.db.scalars(stmt).all()
        return [
            AuditEntry(
                id=row.id,
                user_id=row.user_id,
                action=row.action,
                details=dict(row.details) if isinstance(row.details, dict) else {},
                created_at=row.created_at,
            )
            for row in rows
        ]


class AuditLogger:
    """High-level audit recorder enforcing redaction prior to append-only persistence."""

    def __init__(
        self,
        store: AuditStore | None = None,
        redact_fn: Callable[[Any], Any] = redact_payload,
    ) -> None:
        """Initialize the audit logger with a backing store and redaction function."""
        self.store: AuditStore = store if store is not None else InMemoryAuditStore()
        self.redact_fn = redact_fn

    def record(
        self,
        action: str,
        details: Mapping[str, Any] | None = None,
        user_id: uuid.UUID | None = None,
        tenant_context: TenantContext | None = None,
    ) -> AuditEntry:
        """Sanitize event details and append an immutable entry to the audit store."""
        clean_action = action.strip()
        if not clean_action:
            raise ValueError("Audit action must not be empty")

        raw_details: dict[str, Any] = dict(details) if details is not None else {}
        if tenant_context is not None:
            raw_details.setdefault("tenant_slug", tenant_context.tenant_slug)
            raw_details.setdefault("tenant_id", tenant_context.tenant_id)
            raw_details.setdefault("role", tenant_context.role)

        resolved_user_id = (
            user_id
            if user_id is not None
            else (tenant_context.user_db_id if tenant_context is not None else None)
        )

        sanitized = self.redact_fn(raw_details)
        sanitized_details = sanitized if isinstance(sanitized, dict) else {"value": sanitized}

        entry = AuditEntry(
            id=uuid.uuid4(),
            user_id=resolved_user_id,
            action=clean_action,
            details=sanitized_details,
            created_at=datetime.now(UTC),
        )
        self.store.append(entry)
        return entry

    def list_recent(
        self,
        action: str | None = None,
        user_id: uuid.UUID | None = None,
        limit: int = DEFAULT_AUDIT_LIST_LIMIT,
    ) -> list[AuditEntry]:
        """Retrieve recent audit entries filtered optionally by action and user ID."""
        return self.store.list_entries(action=action, user_id=user_id, limit=limit)
