"""Unit Tests for PII/Secret Redaction and Append-Only Audit Logging (T4.3).

Purpose:
    Verifies pattern redaction across emails, provider keys, auth headers, PEM blocks,
    and hex/base64 secrets while preserving safe hashes and documentation URLs,
    as well as append-only AuditLogger persistence in memory and SQLAlchemy sessions.
"""

import uuid
from typing import Any

import pytest

from db.models import AuditLog
from security.audit import (
    AUDIT_ACTION_APPROVAL_DECISION,
    AUDIT_ACTION_QUERY,
    AuditLogger,
    SQLAlchemyAuditStore,
)
from security.redaction import (
    REDACTED_EMAIL,
    REDACTED_HEADER,
    REDACTED_SECRET,
    contains_unredacted_secret,
    redact_payload,
    redact_text,
)
from security.tenancy import TenantResolver


class _ScalarResult:
    """Minimal scalars() query wrapper."""

    def __init__(self, rows: list[AuditLog]) -> None:
        self._rows = rows

    def all(self) -> list[AuditLog]:
        return self._rows


class _FakeAuditSession:
    """Minimal SQLAlchemy Session double capturing AuditLog inserts and commits."""

    def __init__(self) -> None:
        self.rows: list[AuditLog] = []
        self.commits: int = 0

    def add(self, instance: Any) -> None:
        if isinstance(instance, AuditLog):
            self.rows.append(instance)

    def commit(self) -> None:
        self.commits += 1

    def scalars(self, _stmt: Any) -> _ScalarResult:
        return _ScalarResult(list(reversed(self.rows)))


def test_redact_text_scrubs_emails_tokens_headers_and_entropy() -> None:
    """Emails, provider prefixes, auth headers, PEM blocks, hex, and base64 are redacted."""
    hex_digest = "a1b2c3d4e5f6" * 4  # 48 hex chars
    b64_secret = "AbCdEf0123456789GhIjKlMnOpQrStUvWxYz+/=="
    sample = (
        "Contact alice.dev@example.org using ghp_1234567890abcdefABCD "
        "and sk-or-v1-abcd1234efgh5678, or nvapi-1234567890abcdef, "
        "or pk-lf-12345678abcd, or AKIA1234567890ABCDEF, "
        "with Authorization Bearer superSecretJwtToken12345, "
        f"hex={hex_digest}, and b64={b64_secret}."
    )

    scrubbed = redact_text(sample)

    assert "alice.dev@example.org" not in scrubbed
    assert "ghp_1234567890abcdefABCD" not in scrubbed
    assert "sk-or-v1-abcd1234efgh5678" not in scrubbed
    assert "nvapi-1234567890abcdef" not in scrubbed
    assert "pk-lf-12345678abcd" not in scrubbed
    assert "AKIA1234567890ABCDEF" not in scrubbed
    assert "superSecretJwtToken12345" not in scrubbed
    assert hex_digest not in scrubbed
    assert b64_secret not in scrubbed

    assert REDACTED_EMAIL in scrubbed
    assert REDACTED_SECRET in scrubbed
    assert REDACTED_HEADER in scrubbed
    assert contains_unredacted_secret(sample) is True
    assert contains_unredacted_secret(scrubbed) is False


def test_redact_text_scrubs_pem_private_key_block() -> None:
    """Multi-line PEM private key blocks are replaced with [REDACTED_SECRET]."""
    pem = (
        "key:\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEAtestline123456\n"
        "-----END RSA PRIVATE KEY-----\n"
        "done"
    )
    scrubbed = redact_text(pem)
    assert "MIIEowIBAAKCAQEAtestline123456" not in scrubbed
    assert REDACTED_SECRET in scrubbed


def test_redact_payload_masks_sensitive_keys_and_preserves_safe_hashes() -> None:
    """Nested header/secret keys are masked while safe URLs, UUIDs, and SHA-256 hashes stay."""
    safe_sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    safe_url = "https://fastapi.tiangolo.com/tutorial/dependencies/tutorial001/"
    chunk_uuid = "6f4e5c21-8b4d-4d9d-9a8a-3e1c9d7b5f01"

    payload = {
        "headers": {
            "Authorization": "Bearer topsecret12345",
            "Cookie": "session=xyz",
            "X-API-Key": "custom-secret",
        },
        "openrouter_api_key": "sk-or-v1-9999999999",
        "payload_hash": safe_sha256,
        "chunk_id": chunk_uuid,
        "references": [safe_url, "user@fastapi.org"],
        "tuple_meta": ("normal prose", "github_pat_1234567890abcdef1234"),
    }

    redacted = redact_payload(payload)

    assert redacted["headers"]["Authorization"] == REDACTED_HEADER
    assert redacted["headers"]["Cookie"] == REDACTED_HEADER
    assert redacted["headers"]["X-API-Key"] == REDACTED_HEADER
    assert redacted["openrouter_api_key"] == REDACTED_SECRET
    assert redacted["payload_hash"] == safe_sha256
    assert redacted["chunk_id"] == chunk_uuid
    assert redacted["references"][0] == safe_url
    assert redacted["references"][1] == REDACTED_EMAIL
    assert redacted["tuple_meta"][0] == "normal prose"
    assert redacted["tuple_meta"][1] == REDACTED_SECRET


def test_audit_logger_redacts_details_and_filters_recent_entries() -> None:
    """AuditLogger attaches tenant metadata, redacts secrets, and queries append-only store."""
    resolver = TenantResolver()
    maint_ctx = resolver.resolve("maintainer")
    comm_ctx = resolver.resolve("community")

    audit = AuditLogger()
    entry1 = audit.record(
        AUDIT_ACTION_QUERY,
        details={"question": "Email admin@example.com with ghp_1234567890abcdef"},
        tenant_context=comm_ctx,
    )
    entry2 = audit.record(
        AUDIT_ACTION_APPROVAL_DECISION,
        details={"decision": "approved", "payload_hash": "f" * 64},
        tenant_context=maint_ctx,
    )

    assert entry1.user_id == comm_ctx.user_db_id
    assert "admin@example.com" not in entry1.details["question"]
    assert "ghp_1234567890abcdef" not in entry1.details["question"]
    assert entry2.details["payload_hash"] == "f" * 64
    assert entry2.details["tenant_slug"] == "maintainer"

    recent_all = audit.list_recent()
    assert [e.id for e in recent_all] == [entry2.id, entry1.id]

    only_approvals = audit.list_recent(action=AUDIT_ACTION_APPROVAL_DECISION)
    assert [e.id for e in only_approvals] == [entry2.id]

    only_comm = audit.list_recent(user_id=comm_ctx.user_db_id)
    assert [e.id for e in only_comm] == [entry1.id]

    with pytest.raises(ValueError, match="Audit action"):
        audit.record("   ")


def test_sqlalchemy_audit_store_persists_and_reads_rows() -> None:
    """SQLAlchemyAuditStore persists sanitized AuditLog ORM rows and commits."""
    fake_db = _FakeAuditSession()
    store = SQLAlchemyAuditStore(fake_db)  # type: ignore[arg-type]
    audit = AuditLogger(store=store)
    uid = uuid.uuid4()

    created = audit.record(
        "security_block",
        details={"token": "sk-proj-secret123456", "reason": "prompt injection"},
        user_id=uid,
    )

    assert fake_db.commits == 1
    assert len(fake_db.rows) == 1
    stored_row = fake_db.rows[0]
    assert stored_row.action == "security_block"
    assert stored_row.user_id == uid
    assert stored_row.details["token"] == REDACTED_SECRET

    listed = audit.list_recent()
    assert len(listed) == 1
    assert listed[0].id == created.id
