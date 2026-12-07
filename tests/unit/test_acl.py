"""Unit tests for ACL filter resolution.

Verifies role-to-ACL mappings and fail-closed security.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from db.models import Chunk
from retrieval.acl import (
    ACL_LEVEL_MAINTAINER,
    ACL_LEVEL_PUBLIC,
    ACLViolationError,
    RetrievalFilter,
    apply_retrieval_filters,
    assert_chunks_within_acl,
    get_allowed_acl_levels,
    validate_allowed_acls,
)
from retrieval.dense import RetrievedChunk


def test_community_role_allowed_acls():
    """Verify community role only receives public ACL access."""
    levels = get_allowed_acl_levels("community")
    assert levels == [ACL_LEVEL_PUBLIC]


def test_maintainer_role_allowed_acls():
    """Verify maintainer role receives public and maintainer ACL access."""
    levels = get_allowed_acl_levels("maintainer")
    assert set(levels) == {ACL_LEVEL_PUBLIC, ACL_LEVEL_MAINTAINER}


def test_admin_role_allowed_acls():
    """Verify admin role receives public and maintainer ACL access."""
    levels = get_allowed_acl_levels("admin")
    assert set(levels) == {ACL_LEVEL_PUBLIC, ACL_LEVEL_MAINTAINER}


def test_unknown_role_fails_closed():
    """Verify invalid or unconfigured roles raise ValueError."""
    with pytest.raises(ValueError, match="Unauthorized or unrecognized role"):
        get_allowed_acl_levels("anonymous_guest")


def test_validate_allowed_acls_normalizes_and_rejects_invalid():
    """Verify ACL normalization, deduplication, and fail-closed validation."""
    assert validate_allowed_acls([" PUBLIC ", "maintainer", "public"]) == [
        "public",
        "maintainer",
    ]

    with pytest.raises(ValueError, match="allowed_acls must not be empty"):
        validate_allowed_acls([])

    with pytest.raises(ValueError, match="allowed_acls must not be empty"):
        validate_allowed_acls(["   "])

    with pytest.raises(ValueError, match="Unrecognized ACL level"):
        validate_allowed_acls(["public", "top_secret"])


def test_apply_retrieval_filters_enforces_chunk_and_document_acls():
    """Verify SQL compilation includes both chunk and document ACL filters when joined."""
    stmt = select(Chunk.id)
    filters = RetrievalFilter(allowed_acls=["public"], source_types=["triage_note"])

    filtered = apply_retrieval_filters(stmt, filters)
    compiled = filtered.compile(dialect=postgresql.dialect())
    sql_str = str(compiled)

    assert "chunks.acl_level IN" in sql_str
    assert "documents.acl_level IN" in sql_str
    assert "documents.source_type IN" in sql_str
    assert ["public"] in compiled.params.values()


def test_assert_chunks_within_acl_blocks_cross_tenant_chunks():
    """Verify defense-in-depth post-query guard raises ACLViolationError on leaks."""
    public_chunk = RetrievedChunk(
        chunk_id="chunk-pub",
        document_id="doc-pub",
        content="FastAPI dependency injection.",
        score=0.9,
        acl_level="public",
    )
    maint_chunk = RetrievedChunk(
        chunk_id="chunk-maint",
        document_id="doc-maint",
        content="Internal triage note.",
        score=0.95,
        acl_level="maintainer",
    )

    comm_filter = RetrievalFilter(allowed_acls=["public"])
    assert_chunks_within_acl([public_chunk], comm_filter)

    with pytest.raises(ACLViolationError, match="chunk-maint"):
        assert_chunks_within_acl([public_chunk, maint_chunk], comm_filter)

    maint_filter = RetrievalFilter(allowed_acls=["public", "maintainer"])
    assert_chunks_within_acl([public_chunk, maint_chunk], maint_filter)
