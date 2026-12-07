"""Unit tests for GitHub Issues and Discussions connectors.

Verifies snapshot loading, PR filtering, GraphQL node parsing, deterministic
hashing, and authentication guards.
"""

import json
from pathlib import Path

import pytest

from ingest.connectors.github_discussions import GitHubDiscussionsConnector
from ingest.connectors.github_issues import GitHubIssuesConnector


def test_github_issues_connector_parse_and_load_jsonl(tmp_path: Path):
    """Verify loading issue JSONL skips PRs, computes hashes, and builds chunks."""
    issues_file = tmp_path / "issues.jsonl"
    issue_record = {
        "number": 501,
        "title": "Depends caching within same request",
        "body": "Does FastAPI call sub-dependencies twice per request?",
        "state": "closed",
        "html_url": "https://github.com/fastapi/fastapi/issues/501",
        "labels": [{"name": "question"}, {"name": "answered"}],
        "created_at": "2024-06-01T08:00:00Z",
        "closed_at": "2024-06-01T10:00:00Z",
        "state_reason": "completed",
        "comments_data": [
            {
                "user": {"login": "tiangolo"},
                "author_association": "OWNER",
                "body": "By default use_cache=True caches dependency results per request.",
                "created_at": "2024-06-01T09:30:00Z",
            }
        ],
    }
    pr_record = {
        "number": 502,
        "title": "Fix typo in docs",
        "body": "Minor typo fix.",
        "state": "closed",
        "html_url": "https://github.com/fastapi/fastapi/pull/502",
        "pull_request": {"url": "https://api.github.com/repos/fastapi/fastapi/pulls/502"},
    }

    issues_file.write_text(
        "\n".join([json.dumps(issue_record), json.dumps(pr_record)]),
        encoding="utf-8",
    )

    connector = GitHubIssuesConnector()
    payloads = connector.load_from_file(issues_file)

    assert len(payloads) == 1
    issue = payloads[0]
    assert issue.source_type == "issue"
    assert issue.number == 501
    assert issue.state == "closed"
    assert issue.labels == ["question", "answered"]
    assert issue.acl_level == "public"
    assert len(issue.content_hash) == 64
    assert issue.content_hash == connector.parse_issue_dict(issue_record).content_hash
    assert len(issue.chunks) == 2
    assert issue.chunks[0].chunk_kind == "body"
    assert issue.chunks[1].chunk_kind == "accepted_answer"
    assert issue.chunks[1].is_accepted_answer is True


def test_github_discussions_connector_parse_graphql_node_and_jsonl(tmp_path: Path):
    """Verify loading GraphQL-shaped discussion JSON creates accepted answer chunks."""
    disc_file = tmp_path / "discussions.json"
    disc_record = {
        "number": 8801,
        "title": "How to return ORJSONResponse globally?",
        "body": "Looking to replace default JSONResponse across all endpoints.",
        "url": "https://github.com/fastapi/fastapi/discussions/8801",
        "closed": True,
        "createdAt": "2025-03-01T12:00:00Z",
        "closedAt": "2025-03-02T09:00:00Z",
        "category": {"name": "Questions"},
        "labels": {"nodes": [{"name": "question"}]},
        "answer": {
            "body": "Pass default_response_class=ORJSONResponse to FastAPI().",
            "createdAt": "2025-03-01T14:00:00Z",
            "author": {"login": "contributor1"},
        },
        "comments": {
            "nodes": [
                {
                    "body": "Pass default_response_class=ORJSONResponse to FastAPI().",
                    "createdAt": "2025-03-01T14:00:00Z",
                    "author": {"login": "contributor1"},
                },
                {
                    "body": "This worked cleanly in my service!",
                    "createdAt": "2025-03-01T15:00:00Z",
                    "author": {"login": "asker"},
                },
            ]
        },
    }

    disc_file.write_text(json.dumps([disc_record]), encoding="utf-8")

    connector = GitHubDiscussionsConnector()
    payloads = connector.load_from_file(disc_file)

    assert len(payloads) == 1
    disc = payloads[0]
    assert disc.source_type == "discussion"
    assert disc.number == 8801
    assert disc.state == "closed"
    assert disc.labels == ["question"]
    assert disc.meta["category"] == "Questions"
    assert disc.meta["resolution"] == "answered"
    assert len(disc.chunks) == 3
    assert disc.chunks[0].chunk_kind == "body"
    assert disc.chunks[1].chunk_kind == "accepted_answer"
    assert disc.chunks[1].is_accepted_answer is True
    assert disc.chunks[2].chunk_kind == "thread"
    assert "This worked cleanly" in disc.chunks[2].content
    for chunk in disc.chunks:
        assert chunk.metadata["source_type"] == "discussion"
        assert chunk.metadata["issue_number"] == 8801


def test_github_discussions_fetch_requires_token(monkeypatch: pytest.MonkeyPatch):
    """Verify fetch_discussions raises ValueError when GITHUB_TOKEN is missing."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    connector = GitHubDiscussionsConnector(token=None)

    with pytest.raises(ValueError, match="GITHUB_TOKEN is required"):
        connector.fetch_discussions()
