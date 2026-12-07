"""GitHub Issues and Discussions Search Tool Module.

Purpose:
    Provides the typed `search_issues` tool with Pydantic argument validation,
    state filtering (`open`/`closed`), optional Discussions inclusion, and
    SQL-level ACL enforcement (R7, GUARDRAILS.md).

Inputs:
    SearchIssuesInput (or compatible dict) containing query, role, state, and top_k.

Outputs:
    SearchToolOutput containing allowed ACLs, candidate metadata, and ToolChunkItems.

Architecture Fit:
    Located in `agent/tools/search_issues.py`. Reuses shared schemas and retry helper
    from `agent/tools/search_docs.py`. Invoked during the `Retrieving` state.
"""

from typing import Any

from pydantic import BaseModel, Field, field_validator

from agent.tools.search_docs import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TOOL_TOP_K,
    MAX_QUERY_CHARS,
    MAX_TOOL_TOP_K,
    SearchToolOutput,
    ToolChunkItem,
    execute_with_retry,
)
from retrieval.acl import RetrievalFilter, get_allowed_acl_levels
from retrieval.pipeline import RetrievalPipeline

VALID_ISSUE_STATES: frozenset[str] = frozenset({"open", "closed"})


class SearchIssuesInput(BaseModel):
    """Validated input schema for the search_issues tool."""

    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    role: str = Field(default="community")
    config: str = Field(default="D")
    state: str | None = Field(default=None)
    include_discussions: bool = Field(default=True)
    top_k: int = Field(default=DEFAULT_TOOL_TOP_K, ge=1, le=MAX_TOOL_TOP_K)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        """Reject whitespace-only queries."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query must not be blank.")
        return cleaned

    @field_validator("state")
    @classmethod
    def validate_state(cls, value: str | None) -> str | None:
        """Validate optional issue state filter ('open' or 'closed')."""
        if value is None:
            return None
        normalized = value.lower().strip()
        if normalized not in VALID_ISSUE_STATES:
            raise ValueError(
                f"Invalid issue state '{value}'. Expected one of {sorted(VALID_ISSUE_STATES)}."
            )
        return normalized


class SearchIssuesTool:
    """Typed retrieval tool scoped to GitHub issues and Discussions."""

    name: str = "search_issues"

    def __init__(
        self,
        pipeline: RetrievalPipeline,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        """Initialize SearchIssuesTool with a configured RetrievalPipeline."""
        self.pipeline = pipeline
        self.max_retries = max_retries

    def run(self, raw_args: SearchIssuesInput | dict[str, Any]) -> SearchToolOutput:
        """Validate arguments and retrieve issue/discussion chunks enforcing ACLs."""
        args = SearchIssuesInput.model_validate(raw_args)
        allowed_acls = get_allowed_acl_levels(args.role)
        source_types = ["issue", "discussion"] if args.include_discussions else ["issue"]
        metadata_filters = {"state": args.state} if args.state else {}

        retrieval_filter = RetrievalFilter(
            allowed_acls=allowed_acls,
            source_types=source_types,
            metadata_filters=metadata_filters,
        )

        res = execute_with_retry(
            lambda: self.pipeline.retrieve(
                args.query,
                filters=retrieval_filter,
                config=args.config,
                top_k=args.top_k,
            ),
            self.max_retries,
        )

        return SearchToolOutput(
            tool=self.name,
            query=args.query,
            allowed_acls=allowed_acls,
            chunks=[ToolChunkItem.from_retrieved(c) for c in res.chunks],
            candidate_count=res.candidate_count,
            reranked=res.reranked,
        )
