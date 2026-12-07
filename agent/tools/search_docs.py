"""Documentation Search Tool Module.

Purpose:
    Provides the typed `search_docs` tool with Pydantic argument validation,
    transient-failure retry logic, and ACL-enforced retrieval scoped to official
    documentation and code docstrings (R7, GUARDRAILS.md).

Inputs:
    SearchDocsInput (or compatible dict) containing query, role, config, and top_k.

Outputs:
    SearchToolOutput containing allowed ACLs, candidate metadata, and ToolChunkItems.

Architecture Fit:
    Located in `agent/tools/search_docs.py`. Invoked during the `Retrieving` state.
"""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field, field_validator

from retrieval.acl import RetrievalFilter, get_allowed_acl_levels
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline

DOCS_SOURCE_TYPES: tuple[str, ...] = ("doc", "code_doc")
DEFAULT_TOOL_TOP_K: int = 5
MAX_TOOL_TOP_K: int = 20
DEFAULT_MAX_RETRIES: int = 1
MAX_QUERY_CHARS: int = 2000


class ToolChunkItem(BaseModel):
    """Serializable chunk representation returned by search tools."""

    chunk_id: str
    document_id: str
    content: str
    score: float
    acl_level: str
    heading_path: str = ""
    url: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_retrieved(cls, chunk: RetrievedChunk) -> "ToolChunkItem":
        """Construct a ToolChunkItem from a RetrievedChunk dataclass."""
        return cls(
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            content=chunk.content,
            score=chunk.score,
            acl_level=chunk.acl_level,
            heading_path=chunk.heading_path,
            url=chunk.url,
            meta=dict(chunk.meta),
        )


class SearchDocsInput(BaseModel):
    """Validated input schema for the search_docs tool."""

    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    role: str = Field(default="community")
    config: str = Field(default="D")
    top_k: int = Field(default=DEFAULT_TOOL_TOP_K, ge=1, le=MAX_TOOL_TOP_K)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        """Reject whitespace-only queries."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query must not be blank.")
        return cleaned


class SearchToolOutput(BaseModel):
    """Standardized output schema returned by search_docs and search_issues."""

    tool: str
    query: str
    allowed_acls: list[str]
    chunks: list[ToolChunkItem]
    candidate_count: int
    reranked: bool


def execute_with_retry[T](fn: Callable[[], T], max_retries: int) -> T:
    """Execute a tool operation with bounded retries on transient runtime/OS errors."""
    attempts = 0
    while True:
        try:
            return fn()
        except (RuntimeError, OSError):
            if attempts >= max_retries:
                raise
            attempts += 1


class SearchDocsTool:
    """Typed retrieval tool scoped to official documentation sources."""

    name: str = "search_docs"

    def __init__(
        self,
        pipeline: RetrievalPipeline,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        """Initialize SearchDocsTool with a configured RetrievalPipeline."""
        self.pipeline = pipeline
        self.max_retries = max_retries

    def run(self, raw_args: SearchDocsInput | dict[str, Any]) -> SearchToolOutput:
        """Validate arguments and retrieve documentation chunks enforcing ACLs."""
        args = SearchDocsInput.model_validate(raw_args)
        allowed_acls = get_allowed_acl_levels(args.role)
        retrieval_filter = RetrievalFilter(
            allowed_acls=allowed_acls,
            source_types=list(DOCS_SOURCE_TYPES),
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
