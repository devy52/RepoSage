"""Maintainer Draft Reply Tool Module.

Purpose:
    Generates cited draft replies for GitHub issues behind maintainer role gating,
    code-level citation validation, and SHA-256 payload hashing for downstream
    human approval verification (R7, R8, ADR-010, GUARDRAILS.md).

Inputs:
    DraftReplyInput (or compatible dict) containing question, role, tenant_id,
    evidence_chunks, target_repo, and optional issue_number.

Outputs:
    DraftReplyOutput with `status="pending"`, validated citations, and `payload_hash`.

Architecture Fit:
    Located in `agent/tools/draft_reply.py`. Invoked during `Drafting` state prior
    to `AwaitingApproval` and `create_draft_comment`.
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, Field, field_validator

from agent.responder import Responder
from agent.tools.search_docs import MAX_QUERY_CHARS, ToolChunkItem
from retrieval.dense import RetrievedChunk
from router.router import ModelRouter

AUTHORIZED_DRAFT_ROLES: frozenset[str] = frozenset({"maintainer", "admin"})
DEFAULT_SANDBOX_REPO: str = "sandbox/reposage-sandbox"


def canonicalize_draft_body(body: str) -> str:
    """Normalize line endings (`\\r\\n` and `\\r` -> `\\n`) without altering Markdown whitespace."""
    return body.replace("\r\n", "\n").replace("\r", "\n")


def canonicalize_cited_chunk_ids(cited_chunk_ids: Sequence[str]) -> list[str]:
    """Return sorted, deduplicated, trimmed non-empty citation chunk IDs."""
    return sorted({cid.strip() for cid in cited_chunk_ids if cid and cid.strip()})


def compute_draft_payload_hash(
    target_repo: str,
    issue_number: int | None,
    body: str,
    *,
    tenant_id: str,
    cited_chunk_ids: Sequence[str],
) -> str:
    """Compute canonical SHA-256 hash binding destination, tenant, citations, and body.

    Uses compact sorted JSON (`separators=(",", ":")`) so Python and browser
    `JSON.stringify` produce identical digests. Only line endings are normalized
    in `body` so Markdown/code indentation stays hash-sensitive.
    """
    payload = {
        "body": canonicalize_draft_body(body),
        "cited_chunk_ids": canonicalize_cited_chunk_ids(cited_chunk_ids),
        "issue_number": issue_number,
        "target_repo": target_repo.strip(),
        "tenant_id": tenant_id.strip(),
    }
    serialized = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class DraftReplyInput(BaseModel):
    """Validated input schema for the draft_reply tool."""

    question: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)
    role: str = Field(default="maintainer")
    tenant_id: str = Field(..., min_length=1)
    evidence_chunks: list[ToolChunkItem] = Field(..., min_length=1)
    issue_number: int | None = Field(default=None, ge=1)
    target_repo: str = Field(default=DEFAULT_SANDBOX_REPO, min_length=3)

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, value: str) -> str:
        """Reject blank/whitespace-only tenant IDs (fail closed)."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("tenant_id must not be blank.")
        return cleaned


class DraftReplyOutput(BaseModel):
    """Output schema representing a pending maintainer reply draft."""

    tool: str = "draft_reply"
    status: str = "pending"
    body: str
    cited_chunk_ids: list[str]
    citations_valid: bool
    payload_hash: str
    target_repo: str
    issue_number: int | None = None


class DraftReplyTool:
    """Generates cited draft replies restricted to maintainer/admin roles."""

    name: str = "draft_reply"

    def __init__(
        self,
        responder: Responder | None = None,
        router: ModelRouter | None = None,
        generator_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        """Initialize DraftReplyTool with responder, optional router, or generator_fn."""
        self.responder = responder or Responder()
        self.router = router
        self.generator_fn = generator_fn

    def run(self, raw_args: DraftReplyInput | dict[str, Any]) -> DraftReplyOutput:
        """Validate permissions, generate cited draft, verify citations, and hash payload."""
        args = DraftReplyInput.model_validate(raw_args)

        if args.role.lower().strip() not in AUTHORIZED_DRAFT_ROLES:
            raise PermissionError(f"Role '{args.role}' is not authorized to draft replies.")

        retrieved_chunks = [
            RetrievedChunk(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                content=c.content,
                score=c.score,
                acl_level=c.acl_level,
                heading_path=c.heading_path,
                url=c.url,
                meta=dict(c.meta),
            )
            for c in args.evidence_chunks
        ]

        sys_prompt, user_prompt = self.responder.format_prompt(args.question, retrieved_chunks)

        if self.generator_fn is not None:
            draft_body = self.generator_fn(sys_prompt, user_prompt)
        elif self.router is not None:
            messages = [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ]
            draft_body = self.router.call("generator", messages).text
        else:
            refs = ", ".join(f"[{c.chunk_id}]" for c in retrieved_chunks)
            draft_body = (
                f"Thanks for reporting this! Based on the FastAPI documentation and "
                f"related threads ({refs}), please review the cited references above."
            )

        evidence_ids = {c.chunk_id for c in args.evidence_chunks}
        is_valid, cited_ids, invalid_ids = self.responder.validate_citations(
            draft_body, evidence_ids
        )
        if not is_valid:
            raise ValueError(f"Draft contains invalid citations not in evidence: {invalid_ids}")

        payload_hash = compute_draft_payload_hash(
            target_repo=args.target_repo,
            issue_number=args.issue_number,
            body=draft_body,
            tenant_id=args.tenant_id,
            cited_chunk_ids=cited_ids,
        )

        return DraftReplyOutput(
            body=draft_body,
            cited_chunk_ids=cited_ids,
            citations_valid=True,
            payload_hash=payload_hash,
            target_repo=args.target_repo,
            issue_number=args.issue_number,
        )
