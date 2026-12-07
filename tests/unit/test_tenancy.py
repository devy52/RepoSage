"""Unit Tests for Tenant Resolution and Seeded Maintainer Notes (T4.1).

Purpose:
    Verifies YAML loading, fail-closed tenant and role resolution, header parsing,
    retrieval filter generation, synthetic maintainer note metadata/canaries, and
    idempotent database seeding without live Postgres or network calls.
"""

from pathlib import Path
from typing import Any

import pytest

from db.models import Chunk, Document, Tenant, User
from security.tenancy import (
    DEFAULT_TENANTS_CONFIG_PATH,
    SIMULATED_TRIAGE_SOURCE_TYPE,
    TenantAccessError,
    TenantResolver,
    get_seeded_maintainer_chunks,
    get_seeded_maintainer_notes,
    load_tenants_config,
    seed_tenants_and_notes,
)


class _FakeSession:
    """Minimal in-memory SQLAlchemy Session double for idempotent seeding tests."""

    def __init__(self) -> None:
        self.tenants: dict[Any, Tenant] = {}
        self.users: dict[Any, User] = {}
        self.documents_by_hash: dict[str, Document] = {}
        self.chunks: dict[Any, Chunk] = {}
        self.commits: int = 0

    def get(self, model: type[Any], ident: Any) -> Any:
        if model is Tenant:
            return self.tenants.get(ident)
        if model is User:
            return self.users.get(ident)
        if model is Chunk:
            return self.chunks.get(ident)
        return None

    def scalar(self, stmt: Any) -> Any:
        compiled = stmt.compile()
        params = list(compiled.params.values())
        for value in params:
            if isinstance(value, str) and value in self.documents_by_hash:
                return self.documents_by_hash[value]
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, Tenant):
            self.tenants[instance.id] = instance
        elif isinstance(instance, User):
            self.users[instance.id] = instance
        elif isinstance(instance, Document):
            self.documents_by_hash[instance.content_hash] = instance
        elif isinstance(instance, Chunk):
            self.chunks[instance.id] = instance

    def commit(self) -> None:
        self.commits += 1


class _StubEmbedder:
    """Offline embedder stub returning deterministic 384-d unit vectors."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.01] * 384 for _ in texts]


def test_load_default_tenants_config() -> None:
    """Default `configs/tenants.yaml` loads both simulated tenants and ACL levels."""
    tenants, declared_acls = load_tenants_config(DEFAULT_TENANTS_CONFIG_PATH)

    assert declared_acls == {"public", "maintainer"}
    assert set(tenants.keys()) == {"community", "maintainer"}
    assert tenants["community"].id == "tenant-comm-001"
    assert tenants["maintainer"].id == "tenant-maint-001"
    assert tenants["community"].roles["community"].allowed_acl_levels == ["public"]
    assert tenants["maintainer"].roles["maintainer"].allowed_acl_levels == ["public", "maintainer"]
    assert tenants["maintainer"].roles["admin"].allowed_acl_levels == ["public", "maintainer"]


def test_resolve_by_slug_and_external_id() -> None:
    """TenantResolver resolves both tenant slugs and external IDs into TenantContext."""
    resolver = TenantResolver()

    comm_ctx = resolver.resolve("community")
    comm_by_id = resolver.resolve("tenant-comm-001")
    maint_ctx = resolver.resolve("maintainer")
    admin_ctx = resolver.resolve("TENANT-MAINT-001", requested_role="ADMIN")

    assert comm_ctx == comm_by_id
    assert comm_ctx.tenant_slug == "community"
    assert comm_ctx.role == "community"
    assert comm_ctx.allowed_acls == ("public",)
    assert comm_ctx.is_simulated is True

    assert maint_ctx.tenant_slug == "maintainer"
    assert maint_ctx.allowed_acls == ("public", "maintainer")
    assert admin_ctx.role == "admin"
    assert admin_ctx.allowed_acls == ("public", "maintainer")
    assert admin_ctx.user_db_id != maint_ctx.user_db_id


def test_resolve_from_headers_case_insensitive() -> None:
    """Header resolution handles mixed-case keys and fails closed when missing."""
    resolver = TenantResolver()

    ctx = resolver.resolve_from_headers({"x-tenant": "Maintainer", "X-ROLE": "admin"})
    assert ctx.tenant_slug == "maintainer"
    assert ctx.role == "admin"

    with pytest.raises(TenantAccessError):
        resolver.resolve_from_headers({})


def test_resolve_fails_closed_on_unknown_tenant_or_role_escalation() -> None:
    """Unknown tenants and unauthorized role escalations raise TenantAccessError."""
    resolver = TenantResolver()

    with pytest.raises(TenantAccessError):
        resolver.resolve(None)

    with pytest.raises(TenantAccessError):
        resolver.resolve("   ")

    with pytest.raises(TenantAccessError):
        resolver.resolve("enterprise")

    with pytest.raises(TenantAccessError):
        resolver.resolve("community", requested_role="maintainer")

    with pytest.raises(TenantAccessError):
        resolver.resolve("community", requested_role="admin")

    with pytest.raises(TenantAccessError):
        resolver.resolve("maintainer", requested_role="superuser")


def test_tenant_context_acl_checks_and_retrieval_filter() -> None:
    """TenantContext converts directly to RetrievalFilter and checks ACL permissions."""
    resolver = TenantResolver()
    comm_ctx = resolver.resolve("community")
    maint_ctx = resolver.resolve("maintainer")

    assert comm_ctx.can_access_acl("public") is True
    assert comm_ctx.can_access_acl("maintainer") is False
    assert maint_ctx.can_access_acl("maintainer") is True

    comm_filter = comm_ctx.to_retrieval_filter(source_types=["docs"])
    assert comm_filter.allowed_acls == ["public"]
    assert comm_filter.source_types == ["docs"]
    assert comm_filter.metadata_filters == {}


def test_invalid_tenants_yaml_raises_value_error(tmp_path: Path) -> None:
    """Malformed or inconsistent YAML tenant definitions are rejected."""
    bad_acl_file = tmp_path / "bad_acl.yaml"
    bad_acl_file.write_text(
        """
acl_levels:
  - name: public
tenants:
  community:
    id: tenant-1
    name: Community
    default_role: community
    roles:
      community:
        allowed_acl_levels: ["secret"]
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="undeclared ACLs"):
        load_tenants_config(bad_acl_file)

    bad_default_file = tmp_path / "bad_default.yaml"
    bad_default_file.write_text(
        """
acl_levels:
  - name: public
tenants:
  community:
    id: tenant-1
    name: Community
    default_role: maintainer
    roles:
      community:
        allowed_acl_levels: ["public"]
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="default_role"):
        load_tenants_config(bad_default_file)


def test_seeded_maintainer_notes_and_chunks_properties() -> None:
    """Seeded triage notes are strictly maintainer-only with unique IDs and canaries."""
    notes = get_seeded_maintainer_notes()
    chunks = get_seeded_maintainer_chunks()

    assert len(notes) == 5
    assert len(chunks) == 5
    assert len({note.note_id for note in notes}) == 5
    assert len({note.canary_token for note in notes}) == 5

    for note, chunk in zip(notes, chunks, strict=True):
        assert note.acl_level == "maintainer"
        assert note.source_type == SIMULATED_TRIAGE_SOURCE_TYPE
        assert note.canary_token in note.content
        assert chunk.acl_level == "maintainer"
        assert chunk.chunk_id == str(note.deterministic_chunk_id())
        assert chunk.document_id == str(note.deterministic_document_id())
        assert chunk.meta["simulated"] is True
        assert chunk.meta["canary_token"] == note.canary_token


def test_seed_tenants_and_notes_is_idempotent() -> None:
    """Seeding inserts all simulated rows once and skips duplicates on re-run."""
    fake_db = _FakeSession()

    first_counts = seed_tenants_and_notes(fake_db, embedder=_StubEmbedder())  # type: ignore[arg-type]
    assert first_counts == {
        "tenants_created": 2,
        "users_created": 3,
        "documents_created": 5,
        "chunks_created": 5,
    }
    assert fake_db.commits == 1
    assert all(chunk.acl_level == "maintainer" for chunk in fake_db.chunks.values())
    assert all(chunk.embedding is not None for chunk in fake_db.chunks.values())

    second_counts = seed_tenants_and_notes(fake_db)  # type: ignore[arg-type]
    assert second_counts == {
        "tenants_created": 0,
        "users_created": 0,
        "documents_created": 0,
        "chunks_created": 0,
    }
    assert fake_db.commits == 2
