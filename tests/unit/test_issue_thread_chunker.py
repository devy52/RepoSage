"""Unit tests for IssueThreadChunker.

Verifies separation of original issue/discussion post, accepted/maintainer
answers, discussion comment thread grouping, and metadata population.
"""

from ingest.chunkers.issue_thread import (
    IssueThreadChunker,
    ThreadComment,
    ThreadItem,
)


def test_issue_chunker_separates_body_answer_and_thread():
    """Verify body, accepted/maintainer answer, and regular comments become distinct chunks."""
    item = ThreadItem(
        number=1234,
        title="422 validation error with nested Pydantic model",
        body="When posting nested JSON, FastAPI returns 422.",
        source_type="issue",
        state="closed",
        url="https://github.com/fastapi/fastapi/issues/1234",
        labels=["question", "answered"],
        created_at="2025-01-10T10:00:00Z",
        closed_at="2025-01-11T12:00:00Z",
        resolution="completed",
        comments=[
            ThreadComment(
                author="user_a",
                body="I ran into the exact same issue yesterday.",
                is_accepted_answer=False,
                is_maintainer=False,
            ),
            ThreadComment(
                author="tiangolo",
                body="Ensure the nested field uses a BaseModel subclass rather than a plain dict.",
                is_accepted_answer=True,
                is_maintainer=True,
            ),
            ThreadComment(
                author="user_b",
                body="Thanks, switching to BaseModel resolved it!",
                is_accepted_answer=False,
                is_maintainer=False,
            ),
        ],
    )

    chunker = IssueThreadChunker(max_chars=1500)
    chunks = chunker.chunk(item)

    assert len(chunks) == 3

    # Chunk 0: body
    assert chunks[0].chunk_kind == "body"
    assert chunks[0].is_accepted_answer is False
    assert "422 validation error with nested Pydantic model" in chunks[0].content
    assert "State: closed | Labels: question, answered" in chunks[0].content
    assert "When posting nested JSON, FastAPI returns 422." in chunks[0].content

    # Chunk 1: accepted / maintainer answer
    assert chunks[1].chunk_kind == "accepted_answer"
    assert chunks[1].is_accepted_answer is True
    assert "BaseModel subclass" in chunks[1].content

    # Chunk 2: remaining discussion comments
    assert chunks[2].chunk_kind == "thread"
    assert chunks[2].is_accepted_answer is False
    assert "@user_a: I ran into the exact same issue yesterday." in chunks[2].content
    assert "@user_b: Thanks, switching to BaseModel resolved it!" in chunks[2].content


def test_issue_chunker_metadata_populated():
    """Verify required metadata fields are attached to every generated chunk."""
    item = ThreadItem(
        number=42,
        title="How to pass headers to TestClient?",
        body="Looking for header syntax in TestClient.",
        source_type="discussion",
        state="closed",
        url="https://github.com/fastapi/fastapi/discussions/42",
        labels=["questions"],
        created_at="2025-02-01T00:00:00Z",
        closed_at="2025-02-02T00:00:00Z",
        acl_level="public",
        comments=[
            ThreadComment(
                author="helper",
                body="Pass headers={'X-Token': 'abc'} to client.get().",
                is_accepted_answer=True,
            )
        ],
    )

    chunks = IssueThreadChunker().chunk(item)
    assert len(chunks) == 2

    for idx, chunk in enumerate(chunks):
        meta = chunk.metadata
        assert meta["source_type"] == "discussion"
        assert meta["url"] == "https://github.com/fastapi/fastapi/discussions/42"
        assert meta["issue_number"] == 42
        assert meta["state"] == "closed"
        assert meta["labels"] == ["questions"]
        assert meta["created_at"] == "2025-02-01T00:00:00Z"
        assert meta["closed_at"] == "2025-02-02T00:00:00Z"
        assert meta["acl_level"] == "public"
        assert meta["is_accepted_answer"] == (idx == 1)


def test_issue_chunker_long_thread_splits_by_max_chars():
    """Verify long comment threads split across multiple chunks preserving prefix."""
    comments = [ThreadComment(author=f"user_{i}", body=("word " * 30).strip()) for i in range(4)]
    item = ThreadItem(
        number=99,
        title="Long discussion thread",
        body="Initial post.",
        source_type="issue",
        state="open",
        url="https://github.com/fastapi/fastapi/issues/99",
        comments=comments,
    )

    chunker = IssueThreadChunker(max_chars=250)
    chunks = chunker.chunk(item)

    thread_chunks = [c for c in chunks if c.chunk_kind == "thread"]
    assert len(thread_chunks) >= 2
    for tc in thread_chunks:
        assert tc.heading_path == "Issue #99: Long discussion thread > Discussion"
        assert tc.content.startswith("# Issue #99: Long discussion thread > Discussion")
