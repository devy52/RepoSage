"""GitHub Discussions Connector Module.

Purpose:
    Fetches or loads GitHub Discussions for the FastAPI repository via the GraphQL
    API or local JSON/JSONL snapshots. Extracts accepted answers, category/labels,
    state, and comment threads, and delegates chunking to IssueThreadChunker.

Inputs:
    GitHub GraphQL API responses or local JSON/JSONL discussion snapshot files.

Outputs:
    Lists of ThreadDocumentPayload objects with `source_type="discussion"`.

Architecture Fit:
    Located in `ingest/connectors/github_discussions.py`. Consumed by `ingest/cli.py`
    and delegates chunking to `ingest/chunkers/issue_thread.py`.
"""

import json
import os
from pathlib import Path
from typing import Any

import httpx

from ingest.chunkers.issue_thread import (
    IssueThreadChunker,
    ThreadComment,
    ThreadItem,
)
from ingest.connectors.docs_md import compute_sha256
from ingest.connectors.github_issues import (
    ThreadDocumentPayload,
    _extract_author_login,
    _extract_label_names,
    _load_json_records,
)

GITHUB_GRAPHQL_URL: str = "https://api.github.com/graphql"
DEFAULT_OWNER: str = "fastapi"
DEFAULT_NAME: str = "fastapi"
DEFAULT_TIMEOUT_SECONDS: float = 30.0

DISCUSSIONS_GRAPHQL_QUERY: str = """
query($owner: String!, $name: String!, $first: Int!) {
  repository(owner: $owner, name: $name) {
    discussions(first: $first, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes {
        number
        title
        body
        url
        closed
        createdAt
        closedAt
        category {
          name
        }
        labels(first: 10) {
          nodes {
            name
          }
        }
        answer {
          body
          createdAt
          author {
            login
          }
        }
        comments(first: 20) {
          nodes {
            body
            createdAt
            author {
              login
            }
          }
        }
      }
    }
  }
}
"""


class GitHubDiscussionsConnector:
    """Connector for loading and parsing GitHub Discussions."""

    def __init__(
        self,
        owner: str = DEFAULT_OWNER,
        name: str = DEFAULT_NAME,
        token: str | None = None,
        chunker: IssueThreadChunker | None = None,
    ) -> None:
        """Initialize the GitHub Discussions connector."""
        self.owner = owner
        self.name = name
        self.token = token or os.getenv("GITHUB_TOKEN")
        self.chunker = chunker or IssueThreadChunker()

    def parse_discussion_dict(self, data: dict[str, Any]) -> ThreadDocumentPayload:
        """Parse a raw GraphQL or normalized discussion dict into ThreadDocumentPayload."""
        number = int(data["number"])
        title = str(data.get("title") or "").strip()
        body = str(data.get("body") or "")
        url = str(data.get("url") or "")
        acl_level = str(data.get("acl_level") or "public")
        created_at = data.get("createdAt") or data.get("created_at")
        closed_at = data.get("closedAt") or data.get("closed_at")

        answer_data = data.get("answer")
        has_answer = isinstance(answer_data, dict) and bool(
            str(answer_data.get("body") or "").strip()
        )
        is_closed = (
            bool(data.get("closed"))
            or str(data.get("state") or "").lower() == "closed"
            or has_answer
        )
        state = "closed" if is_closed else "open"

        raw_category = data.get("category")
        category_name: str | None = None
        if isinstance(raw_category, dict) and raw_category.get("name"):
            category_name = str(raw_category["name"])
        elif isinstance(raw_category, str) and raw_category.strip():
            category_name = raw_category.strip()

        labels = _extract_label_names(data.get("labels", []))
        if category_name and not labels:
            labels = [category_name]

        comments: list[ThreadComment] = []
        accepted_key: tuple[str, str] | None = None
        resolution: str | None = data.get("resolution")

        if isinstance(answer_data, dict) and str(answer_data.get("body") or "").strip():
            ans_author = _extract_author_login(answer_data)
            ans_body = str(answer_data.get("body") or "").strip()
            accepted_key = (ans_author, ans_body)
            resolution = resolution or "answered"
            comments.append(
                ThreadComment(
                    author=ans_author,
                    body=ans_body,
                    created_at=answer_data.get("createdAt") or answer_data.get("created_at"),
                    is_accepted_answer=True,
                    is_maintainer=bool(answer_data.get("is_maintainer", False)),
                )
            )

        raw_comments = data.get("comments", [])
        if isinstance(raw_comments, dict) and "nodes" in raw_comments:
            raw_comments = raw_comments["nodes"]

        if isinstance(raw_comments, list):
            for c in raw_comments:
                if not isinstance(c, dict):
                    continue
                c_body = str(c.get("body") or "").strip()
                if not c_body:
                    continue
                c_author = _extract_author_login(c)
                if accepted_key is not None and (c_author, c_body) == accepted_key:
                    continue
                comments.append(
                    ThreadComment(
                        author=c_author,
                        body=c_body,
                        created_at=c.get("createdAt") or c.get("created_at"),
                        is_accepted_answer=bool(c.get("is_accepted_answer", False)),
                        is_maintainer=bool(c.get("is_maintainer", False)),
                    )
                )

        raw_content = json.dumps(data, sort_keys=True, ensure_ascii=False)
        content_hash = compute_sha256(raw_content)

        item = ThreadItem(
            number=number,
            title=title,
            body=body,
            source_type="discussion",
            state=state,
            url=url,
            labels=labels,
            created_at=created_at,
            closed_at=closed_at,
            acl_level=acl_level,
            resolution=resolution,
            comments=comments,
        )
        chunks = self.chunker.chunk(item)

        return ThreadDocumentPayload(
            source_type="discussion",
            url=url,
            number=number,
            state=state,
            labels=labels,
            content_hash=content_hash,
            acl_level=acl_level,
            raw_content=raw_content,
            meta={
                "repo": f"{self.owner}/{self.name}",
                "number": number,
                "title": title,
                "state": state,
                "category": category_name,
                "labels": labels,
                "created_at": created_at,
                "closed_at": closed_at,
                "resolution": resolution,
                "chunk_count": len(chunks),
            },
            chunks=chunks,
        )

    def load_from_file(self, file_path: Path | str) -> list[ThreadDocumentPayload]:
        """Load and parse discussions from a local JSON or JSONL snapshot file."""
        records = _load_json_records(file_path, "Discussions")
        return [self.parse_discussion_dict(record) for record in records]

    def fetch_discussions(self, first: int = 25) -> list[ThreadDocumentPayload]:
        """Fetch discussions from GitHub GraphQL API."""
        if not self.token:
            raise ValueError("GITHUB_TOKEN is required for GitHub GraphQL Discussions API")

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "RepoSage-Ingestor",
        }
        payload = {
            "query": DISCUSSIONS_GRAPHQL_QUERY,
            "variables": {
                "owner": self.owner,
                "name": self.name,
                "first": first,
            },
        }

        with httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, headers=headers) as client:
            resp = client.post(GITHUB_GRAPHQL_URL, json=payload)
            resp.raise_for_status()
            body = resp.json()

        if "errors" in body:
            raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")

        nodes = body.get("data", {}).get("repository", {}).get("discussions", {}).get("nodes", [])
        return [self.parse_discussion_dict(node) for node in nodes if isinstance(node, dict)]
