"""Unit tests for Typed Agent Tools (search_docs, search_issues, draft_reply).

Verifies Pydantic argument validation, transient-error retries, ACL and metadata
filter propagation, role enforcement, citation validation, and payload hashing.
"""

import pytest
from pydantic import ValidationError

from agent.tools.draft_reply import (
    DraftReplyTool,
    compute_draft_payload_hash,
)
from agent.tools.search_docs import SearchDocsTool, ToolChunkItem
from agent.tools.search_issues import SearchIssuesTool
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import PipelineResult


class _SpyPipeline:
    """Spy RetrievalPipeline capturing filters and supporting transient failures."""

    def __init__(self, chunks: list[RetrievedChunk], fail_times: int = 0) -> None:
        self.chunks = chunks
        self.fail_times = fail_times
        self.calls = 0
        self.last_filter: RetrievalFilter | None = None

    def retrieve(
        self,
        query: str,
        filters: RetrievalFilter,
        config: str = "D",
        top_k: int | None = None,
    ) -> PipelineResult:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("Transient DB connection reset")
        self.last_filter = filters
        return PipelineResult(
            config=config,
            chunks=self.chunks[: top_k or len(self.chunks)],
            candidate_count=len(self.chunks),
            reranked=True,
        )


def test_search_docs_tool_validates_args_enforces_acl_and_filters_docs():
    """Verify search_docs enforces ACLs, scopes to doc/code_doc, validates args, and retries."""
    chunk = RetrievedChunk(
        chunk_id="doc-1",
        document_id="d1",
        content="Path parameters use Python type hints.",
        score=0.92,
        acl_level="public",
        heading_path="Tutorial > Path Params",
    )
    spy: object = _SpyPipeline([chunk], fail_times=1)
    tool = SearchDocsTool(pipeline=spy, max_retries=1)  # type: ignore[arg-type]

    output = tool.run({"query": "How to define path params?", "role": "community", "top_k": 3})

    assert spy.calls == 2  # type: ignore[attr-defined]
    assert spy.last_filter is not None  # type: ignore[attr-defined]
    assert spy.last_filter.allowed_acls == ["public"]  # type: ignore[attr-defined]
    assert spy.last_filter.source_types == ["doc", "code_doc"]  # type: ignore[attr-defined]
    assert output.tool == "search_docs"
    assert len(output.chunks) == 1
    assert output.chunks[0].chunk_id == "doc-1"

    with pytest.raises(ValidationError):
        tool.run({"query": "   "})

    with pytest.raises(ValidationError):
        tool.run({"query": "valid", "top_k": 99})


def test_search_issues_tool_applies_state_and_discussion_filters():
    """Verify search_issues propagates state filter, discussions flag, and rejects invalid state."""
    chunk = RetrievedChunk(
        chunk_id="iss-42",
        document_id="d42",
        content="Issue #42 solved with ConfigDict(from_attributes=True).",
        score=0.88,
        acl_level="public",
    )
    spy: object = _SpyPipeline([chunk])
    tool = SearchIssuesTool(pipeline=spy)  # type: ignore[arg-type]

    out_closed = tool.run(
        {
            "query": "ORM ResponseValidationError",
            "role": "maintainer",
            "state": "closed",
            "include_discussions": True,
        }
    )
    assert out_closed.allowed_acls == ["public", "maintainer"]
    assert spy.last_filter.source_types == ["issue", "discussion"]  # type: ignore[attr-defined]
    assert spy.last_filter.metadata_filters == {"state": "closed"}  # type: ignore[attr-defined]

    tool.run({"query": "ORM error", "include_discussions": False})
    assert spy.last_filter.source_types == ["issue"]  # type: ignore[attr-defined]

    with pytest.raises(ValidationError):
        tool.run({"query": "ORM error", "state": "merged"})


def test_draft_reply_tool_requires_maintainer_validates_citations_and_hashes_payload():
    """Verify draft_reply enforces maintainer role, citation validity, and SHA-256 hashing."""
    evidence = [
        ToolChunkItem(
            chunk_id="chunk-1",
            document_id="doc-1",
            content="Use ConfigDict(from_attributes=True) on Pydantic v2 models.",
            score=0.91,
            acl_level="public",
            heading_path="SQL Databases",
        )
    ]

    valid_tool = DraftReplyTool(
        generator_fn=lambda _s, _u: "Try setting ConfigDict(from_attributes=True) [chunk-1]."
    )

    with pytest.raises(PermissionError):
        valid_tool.run(
            {
                "question": "Why does ORM return fail?",
                "role": "community",
                "tenant_id": "community",
                "evidence_chunks": evidence,
            }
        )

    out = valid_tool.run(
        {
            "question": "Why does ORM return fail?",
            "role": "maintainer",
            "tenant_id": "maintainer",
            "evidence_chunks": evidence,
            "issue_number": 101,
            "target_repo": "sandbox/reposage-sandbox",
        }
    )
    assert out.status == "pending"
    assert out.citations_valid is True
    assert out.cited_chunk_ids == ["chunk-1"]
    assert len(out.payload_hash) == 64
    assert out.payload_hash == compute_draft_payload_hash(
        "sandbox/reposage-sandbox",
        101,
        out.body,
        tenant_id="maintainer",
        cited_chunk_ids=["chunk-1"],
    )

    spoof_tool = DraftReplyTool(generator_fn=lambda _s, _u: "Hallucinated citation [chunk-999].")
    with pytest.raises(ValueError, match="invalid citations"):
        spoof_tool.run(
            {
                "question": "Why does ORM return fail?",
                "role": "maintainer",
                "tenant_id": "maintainer",
                "evidence_chunks": evidence,
            }
        )
