"""GitHub Issues Connector Module.

Purpose:
    Fetches or loads GitHub issue threads for the FastAPI repository, filters out
    pull requests, normalizes metadata (state, labels, resolution, timestamps),
    and splits issues into structured chunks using IssueThreadChunker.

Inputs:
    GitHub REST API responses or local JSON/JSONL issue snapshot files.

Outputs:
    Lists of ThreadDocumentPayload objects ready for embedding and DB persistence.

Architecture Fit:
    Located in `ingest/connectors/github_issues.py`. Consumed by `ingest/cli.py`
    and delegates chunking to `ingest/chunkers/issue_thread.py`.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ingest.chunkers.issue_thread import (
    IssueThreadChunker,
    ThreadChunk,
    ThreadComment,
    ThreadItem,
)
from ingest.connectors.docs_md import compute_sha256

GITHUB_API_BASE_URL: str = "https://api.github.com"
DEFAULT_REPO: str = "fastapi/fastapi"
DEFAULT_TIMEOUT_SECONDS: float = 30.0
MAINTAINER_ASSOCIATIONS: tuple[str, ...] = ("OWNER", "MEMBER", "COLLABORATOR")


@dataclass
class ThreadDocumentPayload:
    """Represents an ingested issue or discussion with metadata and parsed chunks."""

    source_type: str
    url: str
    number: int
    state: str
    labels: list[str]
    content_hash: str
    acl_level: str
    raw_content: str
    meta: dict[str, Any] = field(default_factory=dict)
    chunks: list[ThreadChunk] = field(default_factory=list)


def _extract_author_login(comment_data: dict[str, Any]) -> str:
    """Extract author username from REST or normalized comment payloads."""
    author = comment_data.get("author")
    if isinstance(author, dict):
        return str(author.get("login") or "unknown")
    if isinstance(author, str) and author.strip():
        return author.strip()
    user = comment_data.get("user")
    if isinstance(user, dict):
        return str(user.get("login") or "unknown")
    return "unknown"


def _extract_label_names(raw_labels: Any) -> list[str]:
    """Normalize labels from strings, dicts, or GraphQL nodes into a list of names."""
    if isinstance(raw_labels, dict) and "nodes" in raw_labels:
        raw_labels = raw_labels["nodes"]
    if not isinstance(raw_labels, list):
        return []

    names: list[str] = []
    for label in raw_labels:
        if isinstance(label, str):
            names.append(label)
        elif isinstance(label, dict) and label.get("name"):
            names.append(str(label["name"]))
    return names


def _load_json_records(file_path: Path | str, label: str) -> list[dict[str, Any]]:
    """Load a list of JSON object records from a .json or .jsonl file."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"{label} snapshot file not found: {path}")

    records: list[dict[str, Any]] = []
    if path.suffix.lower() == ".jsonl":
        with path.open(encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        records.append(parsed)
        return records

    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]
    if isinstance(raw, dict):
        return [raw]
    raise ValueError(f"Unsupported JSON structure in {path}")


class GitHubIssuesConnector:
    """Connector for loading and parsing GitHub Issues."""

    def __init__(
        self,
        repo: str = DEFAULT_REPO,
        token: str | None = None,
        chunker: IssueThreadChunker | None = None,
    ) -> None:
        """Initialize the GitHub issues connector."""
        self.repo = repo
        self.token = token or os.getenv("GITHUB_TOKEN")
        self.chunker = chunker or IssueThreadChunker()

    def parse_issue_dict(self, data: dict[str, Any]) -> ThreadDocumentPayload:
        """Parse a raw GitHub issue dictionary into a ThreadDocumentPayload.

        Args:
            data: Issue object from GitHub REST API or a local snapshot file.

        Returns:
            ThreadDocumentPayload containing content hash, metadata, and chunks.
        """
        number = int(data["number"])
        title = str(data.get("title") or "").strip()
        body = str(data.get("body") or "")
        state = str(data.get("state") or "open").lower()
        url = str(data.get("html_url") or data.get("url") or "")
        labels = _extract_label_names(data.get("labels", []))
        created_at = data.get("created_at")
        closed_at = data.get("closed_at")
        acl_level = str(data.get("acl_level") or "public")
        resolution = data.get("resolution") or data.get("state_reason")

        raw_comments: Any = data.get("comments_data")
        if raw_comments is None:
            raw_comments = data.get("comments_list")
        if raw_comments is None and isinstance(data.get("comments"), list):
            raw_comments = data.get("comments")
        if not isinstance(raw_comments, list):
            raw_comments = []

        comments: list[ThreadComment] = []
        for c in raw_comments:
            if not isinstance(c, dict):
                continue
            assoc = str(c.get("author_association") or "").upper()
            is_maintainer = bool(c.get("is_maintainer", False)) or assoc in MAINTAINER_ASSOCIATIONS
            comments.append(
                ThreadComment(
                    author=_extract_author_login(c),
                    body=str(c.get("body") or ""),
                    created_at=c.get("created_at"),
                    is_accepted_answer=bool(c.get("is_accepted_answer", False)),
                    is_maintainer=is_maintainer,
                )
            )

        raw_content = json.dumps(data, sort_keys=True, ensure_ascii=False)
        content_hash = compute_sha256(raw_content)

        item = ThreadItem(
            number=number,
            title=title,
            body=body,
            source_type="issue",
            state=state,
            url=url,
            labels=labels,
            created_at=created_at,
            closed_at=closed_at,
            acl_level=acl_level,
            resolution=str(resolution) if resolution is not None else None,
            comments=comments,
        )
        chunks = self.chunker.chunk(item)

        return ThreadDocumentPayload(
            source_type="issue",
            url=url,
            number=number,
            state=state,
            labels=labels,
            content_hash=content_hash,
            acl_level=acl_level,
            raw_content=raw_content,
            meta={
                "repo": self.repo,
                "number": number,
                "title": title,
                "state": state,
                "labels": labels,
                "created_at": created_at,
                "closed_at": closed_at,
                "resolution": resolution,
                "chunk_count": len(chunks),
            },
            chunks=chunks,
        )

    def load_from_file(self, file_path: Path | str) -> list[ThreadDocumentPayload]:
        """Load and parse issues from a local JSON or JSONL snapshot file.

        Skips pull request entries when reading raw GitHub `/issues` snapshots.
        """
        records = _load_json_records(file_path, "Issues")
        return [self.parse_issue_dict(record) for record in records if "pull_request" not in record]

    def fetch_issues(
        self,
        state: str = "closed",
        labels: str = "question",
        per_page: int = 30,
        max_pages: int = 1,
    ) -> list[ThreadDocumentPayload]:
        """Fetch issues from GitHub REST API, filtering out pull requests."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "RepoSage-Ingestor",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        url = f"{GITHUB_API_BASE_URL}/repos/{self.repo}/issues"
        payloads: list[ThreadDocumentPayload] = []

        with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, headers=headers) as client:
            for page in range(1, max_pages + 1):
                params: dict[str, str | int] = {
                    "state": state,
                    "per_page": per_page,
                    "page": page,
                }
                if labels:
                    params["labels"] = labels

                resp = client.get(url, params=params)
                resp.raise_for_status()
                items = resp.json()
                if not isinstance(items, list) or not items:
                    break

                for item in items:
                    if isinstance(item, dict) and "pull_request" not in item:
                        payloads.append(self.parse_issue_dict(item))

                if len(items) < per_page:
                    break

        return payloads
