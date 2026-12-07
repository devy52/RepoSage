"""Access Control List (ACL) Filter Helper Module.

Purpose:
    Provides role-to-ACL mappings and query filter dataclasses ensuring access control
    is strictly evaluated at retrieval time within SQL queries before candidate ranking (ADR-007).

Architecture Fit:
    Located in `retrieval/acl.py`. Consumed by `retrieval/dense.py`, `retrieval/sparse.py`,
    and the API tenant resolution layer.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy import Select

from db.models import Chunk, Document

# Valid ACL levels in the system
ACL_LEVEL_PUBLIC: str = "public"
ACL_LEVEL_MAINTAINER: str = "maintainer"
VALID_ACL_LEVELS: frozenset[str] = frozenset({ACL_LEVEL_PUBLIC, ACL_LEVEL_MAINTAINER})

# Valid user roles
ROLE_COMMUNITY: str = "community"
ROLE_MAINTAINER: str = "maintainer"
ROLE_ADMIN: str = "admin"

ROLE_ACL_MAP: dict[str, list[str]] = {
    ROLE_COMMUNITY: [ACL_LEVEL_PUBLIC],
    ROLE_MAINTAINER: [ACL_LEVEL_PUBLIC, ACL_LEVEL_MAINTAINER],
    ROLE_ADMIN: [ACL_LEVEL_PUBLIC, ACL_LEVEL_MAINTAINER],
}


@dataclass
class RetrievalFilter:
    """Filter specifications applied inside retrieval SQL queries."""

    allowed_acls: list[str]
    source_types: list[str] | None = None
    min_date: datetime | None = None
    metadata_filters: dict = field(default_factory=dict)


def get_allowed_acl_levels(role: str) -> list[str]:
    """Resolve role to its permitted ACL classification levels.

    Fails closed if the role is unrecognized.

    Args:
        role: User role string ('community', 'maintainer', 'admin').

    Returns:
        List of allowed ACL levels (e.g. ['public']).

    Raises:
        ValueError: If role is not configured.
    """
    clean_role = role.lower().strip()
    if clean_role not in ROLE_ACL_MAP:
        raise ValueError(f"Unauthorized or unrecognized role: {role}")
    return list(ROLE_ACL_MAP[clean_role])


class ACLViolationError(PermissionError):
    """Raised when retrieved chunks violate the active tenant ACL boundary."""


class _HasAclLevel(Protocol):
    """Structural protocol for retrieved chunk objects checked at ACL boundaries."""

    chunk_id: str
    acl_level: str


def validate_allowed_acls(allowed_acls: Sequence[str]) -> list[str]:
    """Validate and normalize allowed ACL levels, failing closed on empty/unknown values."""
    normalized: list[str] = []
    seen: set[str] = set()
    for entry in allowed_acls:
        cleaned = entry.strip().lower()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        normalized.append(cleaned)

    if not normalized:
        raise ValueError("allowed_acls must not be empty")

    unknown = [level for level in normalized if level not in VALID_ACL_LEVELS]
    if unknown:
        raise ValueError(f"Unrecognized ACL level(s): {sorted(unknown)}")

    return normalized


def assert_chunks_within_acl(
    chunks: Sequence[_HasAclLevel],
    filters: RetrievalFilter,
) -> None:
    """Verify retrieved chunks strictly stay within `filters.allowed_acls`."""
    allowed = set(validate_allowed_acls(filters.allowed_acls))
    for chunk in chunks:
        chunk_acl = chunk.acl_level.strip().lower()
        if chunk_acl not in allowed:
            raise ACLViolationError(
                f"Chunk '{chunk.chunk_id}' has ACL '{chunk.acl_level}' "
                f"outside allowed {sorted(allowed)}"
            )


def apply_retrieval_filters[*Ts](stmt: Select[*Ts], filters: RetrievalFilter) -> Select[*Ts]:
    """Apply mandatory SQL-level ACL and optional metadata filters before ranking.

    Args:
        stmt: Base SQLAlchemy SELECT statement over Chunk.
        filters: RetrievalFilter with allowed ACL levels and optional constraints.

    Returns:
        Filtered SQLAlchemy SELECT statement preserving selected column types.

    Raises:
        ValueError: If allowed_acls is empty or contains unrecognized ACL levels (fail closed).
    """
    allowed = validate_allowed_acls(filters.allowed_acls)

    stmt = stmt.where(Chunk.acl_level.in_(allowed))

    if filters.source_types:
        stmt = stmt.join(Document, Chunk.document_id == Document.id)
        stmt = stmt.where(Document.acl_level.in_(allowed))
        stmt = stmt.where(Document.source_type.in_(filters.source_types))

    if filters.min_date is not None:
        stmt = stmt.where(Chunk.created_at >= filters.min_date)

    if filters.metadata_filters:
        for key, value in filters.metadata_filters.items():
            stmt = stmt.where(Chunk.meta[key].astext == str(value))

    return stmt
