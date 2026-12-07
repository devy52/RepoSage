"""Issue and Discussion Thread Chunker Module.

Purpose:
    Splits GitHub issues and Discussions into structured chunks separating the
    original post (title, state, labels, body), accepted or maintainer answers,
    and remaining discussion comment threads up to a character limit.

Inputs:
    ThreadItem instances containing issue/discussion metadata and ThreadComment lists.

Outputs:
    Lists of ThreadChunk instances carrying chunk content, kind, and rich metadata.

Architecture Fit:
    Located in `ingest/chunkers/issue_thread.py`. Consumed by
    `ingest/connectors/github_issues.py` and `ingest/connectors/github_discussions.py`.
"""

from dataclasses import dataclass, field
from typing import Any

# Maximum target character count per grouped discussion thread chunk
DEFAULT_MAX_THREAD_CHUNK_CHARS: int = 1500


@dataclass
class ThreadComment:
    """Represents a single comment or answer within an issue or discussion."""

    author: str
    body: str
    created_at: str | None = None
    is_accepted_answer: bool = False
    is_maintainer: bool = False


@dataclass
class ThreadItem:
    """Normalized representation of a GitHub issue or discussion thread."""

    number: int
    title: str
    body: str
    source_type: str
    state: str
    url: str
    labels: list[str] = field(default_factory=list)
    created_at: str | None = None
    closed_at: str | None = None
    acl_level: str = "public"
    resolution: str | None = None
    comments: list[ThreadComment] = field(default_factory=list)


@dataclass
class ThreadChunk:
    """Represents a retrievable chunk extracted from an issue or discussion."""

    content: str
    heading_path: str
    chunk_index: int
    char_count: int
    chunk_kind: str
    is_accepted_answer: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class IssueThreadChunker:
    """Thread-aware chunker for GitHub issues and Discussions."""

    def __init__(self, max_chars: int = DEFAULT_MAX_THREAD_CHUNK_CHARS) -> None:
        """Initialize the IssueThreadChunker with maximum chunk length."""
        if max_chars <= 0:
            raise ValueError("max_chars must be a positive integer.")
        self.max_chars = max_chars

    def chunk(self, item: ThreadItem) -> list[ThreadChunk]:
        """Split a ThreadItem into body, answer, and thread chunks.

        Args:
            item: Normalized ThreadItem containing issue/discussion fields and comments.

        Returns:
            Ordered list of ThreadChunk objects.
        """
        base_meta: dict[str, Any] = {
            "source_type": item.source_type,
            "url": item.url,
            "issue_number": item.number,
            "number": item.number,
            "state": item.state,
            "labels": list(item.labels),
            "created_at": item.created_at,
            "closed_at": item.closed_at,
            "acl_level": item.acl_level,
            "resolution": item.resolution,
        }

        chunks: list[ThreadChunk] = []
        chunk_idx = 0

        # Chunk 0: Original issue/discussion post (title + state + labels + body)
        base_heading = f"{item.source_type.capitalize()} #{item.number}: {item.title}"
        labels_str = ", ".join(item.labels) if item.labels else "none"
        body_text = item.body.strip()
        body_parts = [
            f"# {base_heading}",
            f"State: {item.state} | Labels: {labels_str}",
        ]
        if body_text:
            body_parts.append(f"\n{body_text}")
        body_content = "\n".join(body_parts).strip()

        chunks.append(
            ThreadChunk(
                content=body_content,
                heading_path=base_heading,
                chunk_index=chunk_idx,
                char_count=len(body_content),
                chunk_kind="body",
                is_accepted_answer=False,
                metadata={
                    **base_meta,
                    "heading_path": base_heading,
                    "is_accepted_answer": False,
                    "chunk_kind": "body",
                },
            )
        )
        chunk_idx += 1

        # Partition comments into accepted/maintainer answers vs general discussion
        answer_comments = [
            c for c in item.comments if (c.is_accepted_answer or c.is_maintainer) and c.body.strip()
        ]
        discussion_comments = [
            c
            for c in item.comments
            if not (c.is_accepted_answer or c.is_maintainer) and c.body.strip()
        ]

        # Accepted / maintainer answer chunks (one dedicated chunk per answer)
        answer_heading = f"{base_heading} > Answer"
        for ans in answer_comments:
            ans_content = f"# {answer_heading}\nAuthor: {ans.author}\n\n{ans.body.strip()}"
            chunks.append(
                ThreadChunk(
                    content=ans_content,
                    heading_path=answer_heading,
                    chunk_index=chunk_idx,
                    char_count=len(ans_content),
                    chunk_kind="accepted_answer",
                    is_accepted_answer=True,
                    metadata={
                        **base_meta,
                        "heading_path": answer_heading,
                        "is_accepted_answer": True,
                        "chunk_kind": "accepted_answer",
                        "author": ans.author,
                    },
                )
            )
            chunk_idx += 1

        # Remaining comment thread chunks grouped sequentially up to max_chars
        thread_heading = f"{base_heading} > Discussion"
        thread_prefix = f"# {thread_heading}\n\n"
        current_entries: list[str] = []
        current_len = len(thread_prefix)

        def flush_thread_chunk() -> None:
            nonlocal chunk_idx, current_entries, current_len
            if not current_entries:
                return
            thread_content = thread_prefix + "\n\n".join(current_entries)
            chunks.append(
                ThreadChunk(
                    content=thread_content,
                    heading_path=thread_heading,
                    chunk_index=chunk_idx,
                    char_count=len(thread_content),
                    chunk_kind="thread",
                    is_accepted_answer=False,
                    metadata={
                        **base_meta,
                        "heading_path": thread_heading,
                        "is_accepted_answer": False,
                        "chunk_kind": "thread",
                    },
                )
            )
            chunk_idx += 1
            current_entries = []
            current_len = len(thread_prefix)

        for comment in discussion_comments:
            entry = f"@{comment.author}: {comment.body.strip()}"
            separator_len = 2 if current_entries else 0
            if current_entries and (current_len + separator_len + len(entry)) > self.max_chars:
                flush_thread_chunk()

            current_entries.append(entry)
            current_len += (2 if len(current_entries) > 1 else 0) + len(entry)

        flush_thread_chunk()

        return chunks
