"""FastAPI Documentation Connector.

Purpose:
    Fetches, reads, and parses FastAPI markdown documentation files from a local directory
    or remote GitHub repository at a pinned commit. Generates unique content hashes for
    idempotent ingestion.

Architecture Fit:
    Located in `ingest/connectors/docs_md.py`. Consumed by the ingestion CLI (`ingest/cli.py`)
    and delegates to `ingest/chunkers/markdown.py` for heading-aware chunking.
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ingest.chunkers.markdown import MarkdownChunker

# Pinned default commit SHA for FastAPI documentation reproducibility
DEFAULT_FASTAPI_COMMIT: str = "0.115.6"
DOCS_BASE_URL: str = "https://fastapi.tiangolo.com"


class ChunkProtocol(Protocol):
    """Structural interface shared by MarkdownChunk and CodeChunk."""

    content: str
    chunk_index: int
    char_count: int
    metadata: dict[str, Any]

    @property
    def heading_path(self) -> str:
        """Section or symbol path displayed in chunk provenance."""
        ...


@dataclass
class DocumentPayload:
    """Represents an ingested document with associated metadata and parsed chunks."""

    source_type: str
    url: str
    path: str
    content_hash: str
    acl_level: str
    raw_content: str
    meta: dict[str, Any] = field(default_factory=dict)
    chunks: list[Any] = field(default_factory=list)


def compute_sha256(content: str) -> str:
    """Compute the SHA-256 hash of a string."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class DocsMarkdownConnector:
    """Connector for loading and parsing FastAPI documentation Markdown files."""

    def __init__(
        self,
        docs_dir: Path | str | None = None,
        commit_sha: str = DEFAULT_FASTAPI_COMMIT,
        acl_level: str = "public",
        chunker: MarkdownChunker | None = None,
    ) -> None:
        """Initialize the docs connector with directory path, pinned commit, and ACL level."""
        self.docs_dir = Path(docs_dir) if docs_dir else None
        self.commit_sha = commit_sha
        self.acl_level = acl_level
        self.chunker = chunker or MarkdownChunker()

    def parse_file(self, file_path: Path, relative_to: Path | None = None) -> DocumentPayload:
        """Parse a single Markdown file into a DocumentPayload with chunks.

        Args:
            file_path: Absolute or relative path to the Markdown file.
            relative_to: Optional base directory to determine relative path and doc URL.

        Returns:
            DocumentPayload containing metadata and heading-aware chunks.
        """
        content = file_path.read_text(encoding="utf-8")
        content_hash = compute_sha256(content)

        rel_path = file_path.relative_to(relative_to).as_posix() if relative_to else file_path.name

        # Build FastAPI documentation web URL
        # e.g., docs/en/docs/tutorial/path-params.md -> https://fastapi.tiangolo.com/tutorial/path-params/
        clean_path = rel_path.replace("docs/en/docs/", "").replace(".md", "/")
        doc_url = (
            f"{DOCS_BASE_URL}/{clean_path}" if not clean_path.startswith("http") else clean_path
        )

        chunks = self.chunker.chunk(content, source_path=rel_path)

        return DocumentPayload(
            source_type="doc",
            url=doc_url,
            path=rel_path,
            content_hash=content_hash,
            acl_level=self.acl_level,
            raw_content=content,
            meta={
                "commit_sha": self.commit_sha,
                "file_path": rel_path,
                "file_name": file_path.name,
                "chunk_count": len(chunks),
            },
            chunks=chunks,
        )

    def load_from_directory(self, target_dir: Path | str) -> list[DocumentPayload]:
        """Scan a directory recursively and parse all Markdown files.

        Args:
            target_dir: Directory containing Markdown files.

        Returns:
            List of parsed DocumentPayload objects.
        """
        base_path = Path(target_dir)
        if not base_path.exists() or not base_path.is_dir():
            raise FileNotFoundError(f"Documentation directory not found: {base_path}")

        documents: list[DocumentPayload] = []
        for md_file in sorted(base_path.rglob("*.md")):
            documents.append(self.parse_file(md_file, relative_to=base_path))

        return documents
