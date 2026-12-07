"""Heading-Aware Markdown Chunker Module.

Purpose:
    Splits Markdown documentation into structured chunks based on heading hierarchies
    while strictly preserving fenced code blocks and Markdown tables intact.
    Prepends full heading breadcrumbs (e.g., "Tutorial > Path Parameters") to each chunk.

Architecture Fit:
    Located in `ingest/chunkers/markdown.py`. Used by `ingest/cli.py` and
    documentation connectors to parse Markdown into retrievable passages.
"""

import re
from dataclasses import dataclass, field
from typing import Any

# Chunk size constraints
DEFAULT_MAX_CHUNK_CHARS: int = 1500
MIN_CHUNK_CHARS: int = 80


@dataclass
class MarkdownChunk:
    """Represents a chunk extracted from structured Markdown."""

    content: str
    heading_path: str
    chunk_index: int
    char_count: int
    metadata: dict[str, Any] = field(default_factory=dict)


class MarkdownChunker:
    """Structure-aware chunker for Markdown text.

    Maintains a heading hierarchy stack (h1-h6), preserves code fences and tables,
    and prepends the heading hierarchy to each chunk for context retention.
    """

    HEADING_REGEX = re.compile(r"^(#{1,6})\s+(.+)$")
    CODE_FENCE_REGEX = re.compile(r"^```")
    TABLE_ROW_REGEX = re.compile(r"^\s*\|.*\|\s*$")

    def __init__(self, max_chars: int = DEFAULT_MAX_CHUNK_CHARS) -> None:
        """Initialize the MarkdownChunker with max character target."""
        self.max_chars = max_chars

    def chunk(self, text: str, source_path: str = "") -> list[MarkdownChunk]:
        """Split markdown text into structured chunks.

        Args:
            text: Raw markdown content.
            source_path: Optional file path or URL for metadata.

        Returns:
            List of MarkdownChunk instances with heading paths.
        """
        lines = text.splitlines()
        chunks: list[MarkdownChunk] = []

        # Current heading hierarchy: level (1-6) -> title
        heading_stack: list[tuple[int, str]] = []
        current_lines: list[str] = []
        in_code_block: bool = False
        chunk_idx: int = 0

        def get_current_heading_path() -> str:
            if not heading_stack:
                return "Root"
            return " > ".join(title for _, title in heading_stack)

        def flush_current_chunk() -> None:
            nonlocal chunk_idx, current_lines
            content = "\n".join(current_lines).strip()
            if not content:
                current_lines = []
                return

            heading_path = get_current_heading_path()
            # Prefix heading path to chunk content for grounded vector and sparse retrieval
            full_content = f"# {heading_path}\n\n{content}" if heading_path != "Root" else content

            chunks.append(
                MarkdownChunk(
                    content=full_content,
                    heading_path=heading_path,
                    chunk_index=chunk_idx,
                    char_count=len(full_content),
                    metadata={"source_path": source_path},
                )
            )
            chunk_idx += 1
            current_lines = []

        for line in lines:
            # Check for fenced code block toggle
            if self.CODE_FENCE_REGEX.match(line):
                in_code_block = not in_code_block
                current_lines.append(line)
                continue

            # If inside code block, never treat lines as headings or split points
            if in_code_block:
                current_lines.append(line)
                continue

            # Check for heading
            heading_match = self.HEADING_REGEX.match(line)
            if heading_match:
                # Flush existing accumulated content before starting a new heading section
                if current_lines:
                    flush_current_chunk()

                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()

                # Pop headings of equal or deeper level
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                continue

            # Check if accumulated text exceeds max_chars on a paragraph boundary (empty line)
            current_len = sum(len(ln) + 1 for ln in current_lines)
            if not line.strip() and current_len >= self.max_chars:
                flush_current_chunk()
                continue

            current_lines.append(line)

        # Flush any remaining lines
        if current_lines:
            flush_current_chunk()

        return chunks
