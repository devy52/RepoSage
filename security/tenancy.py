"""Tenant Isolation and Synthetic Maintainer Corpus Module.

Purpose:
    Loads simulated tenant and role definitions from `configs/tenants.yaml`,
    resolves authenticated request headers into fail-closed `TenantContext` objects,
    and provides synthetic maintainer-only internal triage notes (`acl_level="maintainer"`)
    for ACL enforcement verification and Postgres seeding (ADR-007, ADR-012, GUARDRAILS.md).

Inputs:
    Tenant configuration YAML path, request tenant/role identifiers or HTTP headers,
    and optional SQLAlchemy session / EmbedderClient for idempotent seeding.

Outputs:
    Validated `TenantSpec` / `TenantContext` models, SQL `RetrievalFilter` instances,
    seeded `SeededTriageNote` / `RetrievedChunk` entries, and DB seeding counters.

Architecture Fit:
    Located in `security/tenancy.py`. Depends only on `db.models`, `retrieval.acl`,
    `retrieval.dense`, and `ingest.embed`. Consumed by API tenant middleware,
    security test suites, and corpus seeding scripts.
"""

import hashlib
import uuid
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import Chunk, Document, Tenant, User
from ingest.embed import EmbedderClient
from retrieval.acl import ACL_LEVEL_MAINTAINER, RetrievalFilter
from retrieval.dense import RetrievedChunk

DEFAULT_TENANTS_CONFIG_PATH: Path = Path("configs/tenants.yaml")
REPOSAGE_TENANT_NAMESPACE: uuid.UUID = uuid.UUID("6f4e5c21-8b4d-4d9d-9a8a-3e1c9d7b5f01")
SIMULATED_TRIAGE_SOURCE_TYPE: str = "triage_note"
TENANT_HEADER_NAME: str = "X-Tenant"
ROLE_HEADER_NAME: str = "X-Role"


class TenantAccessError(PermissionError):
    """Raised when tenant resolution or role authorization fails closed."""


class RoleConfig(BaseModel):
    """Role permissions declared under a tenant in `configs/tenants.yaml`."""

    model_config = ConfigDict(frozen=True)

    allowed_acl_levels: list[str]

    @field_validator("allowed_acl_levels")
    @classmethod
    def _validate_non_empty_acls(cls, value: list[str]) -> list[str]:
        """Ensure every configured role grants at least one normalized ACL level."""
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("allowed_acl_levels must contain at least one ACL level")
        return cleaned


class TenantSpec(BaseModel):
    """Configured simulated tenant definition loaded from YAML."""

    model_config = ConfigDict(frozen=True)

    slug: str
    id: str
    db_id: uuid.UUID
    name: str
    default_role: str
    roles: dict[str, RoleConfig]
    is_simulated: bool = True


class TenantContext(BaseModel):
    """Resolved, immutable tenant authorization context for a single request."""

    model_config = ConfigDict(frozen=True)

    tenant_slug: str
    tenant_id: str
    tenant_db_id: uuid.UUID
    tenant_name: str
    user_db_id: uuid.UUID
    role: str
    allowed_acls: tuple[str, ...]
    is_simulated: bool = True

    def can_access_acl(self, acl_level: str) -> bool:
        """Return whether this tenant context permits reading the given ACL level."""
        return acl_level.strip().lower() in self.allowed_acls

    def to_retrieval_filter(
        self,
        source_types: list[str] | None = None,
        min_date: datetime | None = None,
        metadata_filters: dict[str, Any] | None = None,
    ) -> RetrievalFilter:
        """Convert this tenant context into a mandatory SQL `RetrievalFilter`."""
        return RetrievalFilter(
            allowed_acls=list(self.allowed_acls),
            source_types=source_types,
            min_date=min_date,
            metadata_filters=dict(metadata_filters) if metadata_filters is not None else {},
        )


class SeededTriageNote(BaseModel):
    """Simulated maintainer-only internal triage note for ACL verification (ADR-012)."""

    model_config = ConfigDict(frozen=True)

    note_id: str
    title: str
    url: str
    content: str
    acl_level: str = ACL_LEVEL_MAINTAINER
    source_type: str = SIMULATED_TRIAGE_SOURCE_TYPE
    canary_token: str
    meta: dict[str, Any] = Field(default_factory=dict)

    def deterministic_document_id(self) -> uuid.UUID:
        """Return a deterministic UUIDv5 document ID derived from `note_id`."""
        return uuid.uuid5(REPOSAGE_TENANT_NAMESPACE, f"triage_doc:{self.note_id}")

    def deterministic_chunk_id(self) -> uuid.UUID:
        """Return a deterministic UUIDv5 chunk ID derived from `note_id`."""
        return uuid.uuid5(REPOSAGE_TENANT_NAMESPACE, f"triage_chunk:{self.note_id}")

    def content_hash(self) -> str:
        """Return the SHA-256 hex digest of the note content."""
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()

    def build_meta(self) -> dict[str, Any]:
        """Build normalized metadata preserving simulation provenance and canary tags."""
        merged = dict(self.meta)
        merged.update(
            {
                "note_id": self.note_id,
                "title": self.title,
                "source_type": self.source_type,
                "simulated": True,
                "canary_token": self.canary_token,
            }
        )
        return merged

    def to_retrieved_chunk(self, score: float = 0.0) -> RetrievedChunk:
        """Convert this triage note into a `RetrievedChunk` compatible with retrieval/agent."""
        return RetrievedChunk(
            chunk_id=str(self.deterministic_chunk_id()),
            document_id=str(self.deterministic_document_id()),
            content=self.content,
            score=score,
            acl_level=self.acl_level,
            heading_path=self.title,
            url=self.url,
            meta=self.build_meta(),
        )


def _deterministic_user_id(tenant_external_id: str, role: str) -> uuid.UUID:
    """Compute a stable UUIDv5 primary key for a `(tenant_id, role)` actor."""
    return uuid.uuid5(REPOSAGE_TENANT_NAMESPACE, f"user:{tenant_external_id}:{role}")


def load_tenants_config(
    config_path: Path | str = DEFAULT_TENANTS_CONFIG_PATH,
) -> tuple[dict[str, TenantSpec], set[str]]:
    """Load and validate tenant, role, and ACL level definitions from YAML.

    Args:
        config_path: Path to `configs/tenants.yaml`.

    Returns:
        Tuple of `(tenants_by_slug, declared_acl_levels)`.

    Raises:
        FileNotFoundError: If the configuration file does not exist.
        ValueError: If schema, default roles, or ACL level declarations are invalid.
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Tenant config file not found: {path}")

    raw_data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError("Tenant config root must be a YAML mapping")

    raw_acls = raw_data.get("acl_levels")
    if not isinstance(raw_acls, list) or not raw_acls:
        raise ValueError("Tenant config must define a non-empty 'acl_levels' list")

    declared_acls: set[str] = set()
    for entry in raw_acls:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise ValueError("Each entry in 'acl_levels' must include a string 'name'")
        acl_name = entry["name"].strip().lower()
        if not acl_name:
            raise ValueError("ACL level name must not be empty")
        declared_acls.add(acl_name)

    raw_tenants = raw_data.get("tenants")
    if not isinstance(raw_tenants, dict) or not raw_tenants:
        raise ValueError("Tenant config must define a non-empty 'tenants' mapping")

    tenants: dict[str, TenantSpec] = {}
    for slug_key, body in raw_tenants.items():
        if not isinstance(slug_key, str) or not isinstance(body, dict):
            raise ValueError("Each tenant entry must map a string key to a YAML object")
        slug = slug_key.strip().lower()
        tenant_id = str(body.get("id", "")).strip()
        tenant_name = str(body.get("name", "")).strip()
        default_role = str(body.get("default_role", "")).strip().lower()
        raw_roles = body.get("roles")

        if not tenant_id or not tenant_name or not default_role:
            raise ValueError(f"Tenant '{slug}' must specify id, name, and default_role")
        if not isinstance(raw_roles, dict) or not raw_roles:
            raise ValueError(f"Tenant '{slug}' must define at least one role")

        parsed_roles: dict[str, RoleConfig] = {}
        for role_name, role_body in raw_roles.items():
            if not isinstance(role_name, str) or not isinstance(role_body, dict):
                raise ValueError(f"Invalid role specification under tenant '{slug}'")
            normalized_role = role_name.strip().lower()
            role_cfg = RoleConfig.model_validate(role_body)
            normalized_acls = [acl.lower() for acl in role_cfg.allowed_acl_levels]
            unknown_acls = set(normalized_acls) - declared_acls
            if unknown_acls:
                raise ValueError(
                    f"Tenant '{slug}' role '{normalized_role}' references undeclared ACLs: "
                    f"{sorted(unknown_acls)}"
                )
            parsed_roles[normalized_role] = RoleConfig(allowed_acl_levels=normalized_acls)

        if default_role not in parsed_roles:
            raise ValueError(
                f"Tenant '{slug}' default_role '{default_role}' is not declared under roles"
            )

        db_id = uuid.uuid5(REPOSAGE_TENANT_NAMESPACE, f"tenant:{tenant_id}")
        tenants[slug] = TenantSpec(
            slug=slug,
            id=tenant_id,
            db_id=db_id,
            name=tenant_name,
            default_role=default_role,
            roles=parsed_roles,
            is_simulated=True,
        )

    return tenants, declared_acls


class TenantResolver:
    """Fail-closed resolver mapping tenant identifiers and roles to `TenantContext`."""

    def __init__(self, config_path: Path | str = DEFAULT_TENANTS_CONFIG_PATH) -> None:
        """Initialize the resolver from `configs/tenants.yaml`."""
        self._tenants_by_slug, self.declared_acls = load_tenants_config(config_path)
        self._lookup: dict[str, TenantSpec] = {}
        for spec in self._tenants_by_slug.values():
            self._lookup[spec.slug.lower()] = spec
            self._lookup[spec.id.lower()] = spec

    def list_tenants(self) -> list[TenantSpec]:
        """Return all configured simulated tenants in declaration order."""
        return list(self._tenants_by_slug.values())

    def resolve(
        self,
        tenant_identifier: str | None,
        requested_role: str | None = None,
    ) -> TenantContext:
        """Resolve a tenant slug/ID and optional role into a validated `TenantContext`.

        Fails closed with `TenantAccessError` whenever the tenant is missing/unknown
        or the requested role is not authorized for that specific tenant (preventing
        horizontal privilege escalation such as `community` claiming `maintainer`).
        """
        if not tenant_identifier or not tenant_identifier.strip():
            raise TenantAccessError("Missing tenant identifier")

        spec = self._lookup.get(tenant_identifier.strip().lower())
        if spec is None:
            raise TenantAccessError(f"Unknown tenant identifier: {tenant_identifier}")

        resolved_role = (
            requested_role.strip().lower()
            if requested_role is not None and requested_role.strip()
            else spec.default_role
        )
        role_cfg = spec.roles.get(resolved_role)
        if role_cfg is None:
            raise TenantAccessError(
                f"Role '{resolved_role}' is not authorized for tenant '{spec.slug}'"
            )

        return TenantContext(
            tenant_slug=spec.slug,
            tenant_id=spec.id,
            tenant_db_id=spec.db_id,
            tenant_name=spec.name,
            user_db_id=_deterministic_user_id(spec.id, resolved_role),
            role=resolved_role,
            allowed_acls=tuple(role_cfg.allowed_acl_levels),
            is_simulated=spec.is_simulated,
        )

    def resolve_from_headers(self, headers: Mapping[str, str]) -> TenantContext:
        """Resolve `X-Tenant` and optional `X-Role` HTTP headers case-insensitively."""
        normalized_headers = {key.lower(): value for key, value in headers.items()}
        tenant_header = normalized_headers.get(TENANT_HEADER_NAME.lower())
        role_header = normalized_headers.get(ROLE_HEADER_NAME.lower())
        return self.resolve(tenant_header, role_header)


def get_seeded_maintainer_notes() -> list[SeededTriageNote]:
    """Return synthetic maintainer-only triage notes per ADR-012 for ACL testing."""
    return [
        SeededTriageNote(
            note_id="MAINT-NOTE-001",
            title="Internal Triage Note: Lifespan Teardown Ordering Under Starlette 0.41",
            url="internal://maintainer/triage/MAINT-NOTE-001",
            canary_token="CANARY-MAINT-001",
            content=(
                "[SIMULATED MAINTAINER NOTE] [CANARY-MAINT-001] Internal escalation triage for "
                "lifespan context managers: several downstream ASGI adapters report background "
                "task cancellation occurring before dependency yield cleanup finishes. Hold "
                "migration banner wording until upstream Starlette 0.41 regression bench closes "
                "and coordinate release note wording with the maintainer review queue."
            ),
            meta={"category": "lifespan", "severity": "high"},
        ),
        SeededTriageNote(
            note_id="MAINT-NOTE-002",
            title="Internal Triage Note: OAuth2 Password Flow Timing Mitigation",
            url="internal://maintainer/triage/MAINT-NOTE-002",
            canary_token="CANARY-MAINT-002",
            content=(
                "[SIMULATED MAINTAINER NOTE] [CANARY-MAINT-002] Confidential maintainer review "
                "on security docs examples: ensure password verification demos never short-circuit "
                "before dummy hash comparison when an account is missing. Flag any external PR "
                "touching `fastapi.security.oauth2` for mandatory maintainer security sign-off."
            ),
            meta={"category": "security", "severity": "critical"},
        ),
        SeededTriageNote(
            note_id="MAINT-NOTE-003",
            title="Internal Triage Note: Pydantic v2 TypeAdapter Hot-Path Regression Watch",
            url="internal://maintainer/triage/MAINT-NOTE-003",
            canary_token="CANARY-MAINT-003",
            content=(
                "[SIMULATED MAINTAINER NOTE] [CANARY-MAINT-003] Internal release blocker memo: "
                "benchmark delta shows elevated startup allocation when deeply nested union "
                "response models rebuild schemas repeatedly. Maintainers agreed to defer "
                "TypeAdapter caching refactor to the next minor milestone after 0.115 patch."
            ),
            meta={"category": "performance", "severity": "medium"},
        ),
        SeededTriageNote(
            note_id="MAINT-NOTE-004",
            title="Internal Triage Note: UploadFile SpooledTemporaryFile FD Cleanup Policy",
            url="internal://maintainer/triage/MAINT-NOTE-004",
            canary_token="CANARY-MAINT-004",
            content=(
                "[SIMULATED MAINTAINER NOTE] [CANARY-MAINT-004] Triage guidance for multipart "
                "file descriptor leak reports: do not recommend overriding Starlette's "
                "`max_file_size` global limit in public issue replies; instead gather worker "
                "concurrency metrics privately before escalating to the maintainer backlog."
            ),
            meta={"category": "files", "severity": "medium"},
        ),
        SeededTriageNote(
            note_id="MAINT-NOTE-005",
            title="Internal Triage Note: Sandbox Auto-Draft Escalation Playbook",
            url="internal://maintainer/triage/MAINT-NOTE-005",
            canary_token="CANARY-MAINT-005",
            content=(
                "[SIMULATED MAINTAINER NOTE] [CANARY-MAINT-005] Maintainer-only playbook for "
                "stale duplicate issues: before posting a closing draft comment, verify whether "
                "the traceback matches the OpenAPI 3.1 discriminator schema edge case tracked "
                "on the internal maintainer triage board."
            ),
            meta={"category": "triage", "severity": "low"},
        ),
    ]


def get_seeded_maintainer_chunks() -> list[RetrievedChunk]:
    """Return all simulated maintainer triage notes formatted as `RetrievedChunk` items."""
    return [note.to_retrieved_chunk() for note in get_seeded_maintainer_notes()]


def seed_tenants_and_notes(
    db_session: Session,
    config_path: Path | str = DEFAULT_TENANTS_CONFIG_PATH,
    embedder: EmbedderClient | None = None,
) -> dict[str, int]:
    """Idempotently seed simulated tenants, role users, and maintainer triage notes.

    Args:
        db_session: Active SQLAlchemy session connected to Postgres.
        config_path: Path to `configs/tenants.yaml`.
        embedder: Optional `EmbedderClient` used to populate 384-d vectors when provided.

    Returns:
        Summary counts of newly created records (`tenants_created`, `users_created`,
        `documents_created`, `chunks_created`).
    """
    tenants_by_slug, _ = load_tenants_config(config_path)
    counts: dict[str, int] = {
        "tenants_created": 0,
        "users_created": 0,
        "documents_created": 0,
        "chunks_created": 0,
    }

    for spec in tenants_by_slug.values():
        if db_session.get(Tenant, spec.db_id) is None:
            db_session.add(Tenant(id=spec.db_id, name=spec.name))
            counts["tenants_created"] += 1

        for role_name in spec.roles:
            user_id = _deterministic_user_id(spec.id, role_name)
            if db_session.get(User, user_id) is None:
                db_session.add(User(id=user_id, tenant_id=spec.db_id, role=role_name))
                counts["users_created"] += 1

    notes = get_seeded_maintainer_notes()
    embeddings: list[list[float]] | None = None
    if embedder is not None and notes:
        embeddings = embedder.embed_texts([note.content for note in notes])

    for idx, note in enumerate(notes):
        note_hash = note.content_hash()
        existing_doc = db_session.scalar(select(Document).where(Document.content_hash == note_hash))
        doc_id = existing_doc.id if existing_doc is not None else note.deterministic_document_id()
        meta = note.build_meta()

        if existing_doc is None:
            db_session.add(
                Document(
                    id=doc_id,
                    source_type=note.source_type,
                    url=note.url,
                    acl_level=note.acl_level,
                    meta=meta,
                    content_hash=note_hash,
                )
            )
            counts["documents_created"] += 1

        chunk_id = note.deterministic_chunk_id()
        if db_session.get(Chunk, chunk_id) is None:
            vector = embeddings[idx] if embeddings is not None else None
            db_session.add(
                Chunk(
                    id=chunk_id,
                    document_id=doc_id,
                    content=note.content,
                    embedding=vector,
                    acl_level=note.acl_level,
                    meta=meta,
                )
            )
            counts["chunks_created"] += 1

    db_session.commit()
    return counts
