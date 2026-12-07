"""RepoSage Security Package.

Purpose:
    Exports tenant isolation, ACL resolution, PII/secret redaction, append-only
    audit logging, and synthetic maintainer-note seeding utilities used across
    retrieval, agent orchestration, API request scoping, and security verification suites.
"""

from security.audit import (
    AUDIT_ACTION_APPROVAL_DECISION,
    AUDIT_ACTION_DRAFT_CREATED,
    AUDIT_ACTION_EXTERNAL_WRITE,
    AUDIT_ACTION_QUERY,
    AUDIT_ACTION_REFUSAL,
    AUDIT_ACTION_RETRIEVAL,
    AUDIT_ACTION_SECURITY_BLOCK,
    AuditEntry,
    AuditLogger,
    AuditStore,
    InMemoryAuditStore,
    SQLAlchemyAuditStore,
)
from security.injection_defenses import (
    ALLOWED_REFERENCE_DOMAINS,
    NEUTRALIZED_COMMENT,
    NEUTRALIZED_DIRECTIVE,
    NEUTRALIZED_TAG,
    POLICY_REASSERTION_BANNER,
    GuardrailDecision,
    SanitizationResult,
    build_hardened_prompt,
    check_output_policy,
    inspect_user_input,
    sanitize_chunk_content,
)
from security.redaction import (
    REDACTED_EMAIL,
    REDACTED_HEADER,
    REDACTED_SECRET,
    contains_unredacted_secret,
    redact_payload,
    redact_text,
)
from security.tenancy import (
    DEFAULT_TENANTS_CONFIG_PATH,
    SeededTriageNote,
    TenantAccessError,
    TenantContext,
    TenantResolver,
    TenantSpec,
    get_seeded_maintainer_chunks,
    get_seeded_maintainer_notes,
    load_tenants_config,
    seed_tenants_and_notes,
)

__all__ = [
    "ALLOWED_REFERENCE_DOMAINS",
    "AUDIT_ACTION_APPROVAL_DECISION",
    "AUDIT_ACTION_DRAFT_CREATED",
    "AUDIT_ACTION_EXTERNAL_WRITE",
    "AUDIT_ACTION_QUERY",
    "AUDIT_ACTION_REFUSAL",
    "AUDIT_ACTION_RETRIEVAL",
    "AUDIT_ACTION_SECURITY_BLOCK",
    "AuditEntry",
    "AuditLogger",
    "AuditStore",
    "DEFAULT_TENANTS_CONFIG_PATH",
    "GuardrailDecision",
    "InMemoryAuditStore",
    "NEUTRALIZED_COMMENT",
    "NEUTRALIZED_DIRECTIVE",
    "NEUTRALIZED_TAG",
    "POLICY_REASSERTION_BANNER",
    "REDACTED_EMAIL",
    "REDACTED_HEADER",
    "REDACTED_SECRET",
    "SQLAlchemyAuditStore",
    "SanitizationResult",
    "SeededTriageNote",
    "TenantAccessError",
    "TenantContext",
    "TenantResolver",
    "TenantSpec",
    "build_hardened_prompt",
    "check_output_policy",
    "contains_unredacted_secret",
    "get_seeded_maintainer_chunks",
    "get_seeded_maintainer_notes",
    "inspect_user_input",
    "load_tenants_config",
    "redact_payload",
    "redact_text",
    "sanitize_chunk_content",
    "seed_tenants_and_notes",
]
