"""Unit tests for SQLAlchemy Database Models.

Verifies table mappings, column definitions, and model defaults.
"""

import uuid

from db.models import (
    Chunk,
    Document,
    EvalCase,
    EvalRun,
    LLMCache,
    Tenant,
    User,
)


def test_tenant_and_user_models():
    """Verify Tenant and User column mappings and defaults."""
    tenant = Tenant(name="Community Tenant")
    assert tenant.name == "Community Tenant"
    assert tenant.__tablename__ == "tenants"

    user = User(tenant_id=uuid.uuid4(), role="community")
    assert user.role == "community"
    assert user.__tablename__ == "users"


def test_document_and_chunk_models():
    """Verify Document and Chunk column mappings."""
    doc = Document(
        source_type="doc",
        url="https://fastapi.tiangolo.com/tutorial/",
        acl_level="public",
        content_hash="hash123",
        meta={"section": "tutorial"},
    )
    assert doc.source_type == "doc"
    assert doc.acl_level == "public"
    assert doc.content_hash == "hash123"

    chunk = Chunk(
        document_id=uuid.uuid4(),
        content="FastAPI is a modern web framework.",
        embedding=[0.1] * 384,
        acl_level="public",
        meta={"heading": "Intro"},
    )
    assert chunk.acl_level == "public"
    assert chunk.embedding is not None and len(chunk.embedding) == 384
    assert chunk.__tablename__ == "chunks"


def test_eval_models():
    """Verify EvalRun and EvalCase models."""
    case = EvalCase(
        case_id="Q-001",
        case_type="answerable",
        question="How to define path parameters?",
        expected_chunks=["chunk-1"],
        key_facts=["Use type hints in path operations"],
        required_behavior="answer",
        split="test",
    )
    assert case.case_id == "Q-001"
    assert case.required_behavior == "answer"
    assert case.__tablename__ == "eval_cases"

    run = EvalRun(
        config="A",
        corpus_manifest="manifest-v1",
        model_ids={"generator": "llama-3"},
    )
    assert run.config == "A"
    assert run.__tablename__ == "eval_runs"


def test_llm_cache_model():
    """Verify LLMCache model mappings."""
    cache = LLMCache(
        cache_key="key123",
        provider="openrouter",
        model_id="llama-3",
        prompt_hash="hashabc",
        response={"text": "OK"},
        tokens_in=10,
        tokens_out=2,
        latency_ms=150.0,
    )
    assert cache.cache_key == "key123"
    assert cache.tokens_in == 10
    assert cache.__tablename__ == "llm_cache"
