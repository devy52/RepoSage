"""FastAPI Python Source Code Connector.

Purpose:
    Scans Python source files in a local repository directory, parses them with
    `PythonASTChunker` into function/class/method chunks, constructs GitHub blob URLs,
    and attaches file path, symbol, and ACL metadata for idempotent ingestion.

Architecture Fit:
    Located in `ingest/connectors/python_code.py`. Consumed by `ingest/cli.py` and
    delegates AST splitting to `ingest/chunkers/python_ast.py`.
"""

from pathlib import Path

from ingest.chunkers.python_ast import PythonASTChunker
from ingest.connectors.docs_md import DEFAULT_FASTAPI_COMMIT, DocumentPayload, compute_sha256

GITHUB_REPO_BASE_URL: str = "https://github.com/fastapi/fastapi"
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {"__pycache__", ".venv", "tests", "test", "scripts", ".git"}
)


class PythonCodeConnector:
    """Connector for loading and AST-chunking Python repository source files."""

    def __init__(
        self,
        code_dir: Path | str | None = None,
        commit_sha: str = DEFAULT_FASTAPI_COMMIT,
        acl_level: str = "public",
        chunker: PythonASTChunker | None = None,
        repo_base_url: str = GITHUB_REPO_BASE_URL,
    ) -> None:
        """Initialize the Python source code connector."""
        self.code_dir = Path(code_dir) if code_dir else None
        self.commit_sha = commit_sha
        self.acl_level = acl_level
        self.chunker = chunker or PythonASTChunker()
        self.repo_base_url = repo_base_url.rstrip("/")

    def parse_file(
        self, file_path: Path, relative_to: Path | None = None
    ) -> DocumentPayload | None:
        """Parse a single `.py` file into a `DocumentPayload`, or `None` if empty."""
        content = file_path.read_text(encoding="utf-8")
        if not content.strip():
            return None

        rel_path = file_path.relative_to(relative_to).as_posix() if relative_to else file_path.name
        chunks = self.chunker.chunk(content, source_path=rel_path)
        if not chunks:
            return None

        # Include relative path in hash so identical empty/boilerplate files do not collide.
        content_hash = compute_sha256(f"{rel_path}\n{content}")
        code_url = f"{self.repo_base_url}/blob/{self.commit_sha}/{rel_path}"

        return DocumentPayload(
            source_type="code_doc",
            url=code_url,
            path=rel_path,
            content_hash=content_hash,
            acl_level=self.acl_level,
            raw_content=content,
            meta={
                "commit_sha": self.commit_sha,
                "file_path": rel_path,
                "file_name": file_path.name,
                "language": "python",
                "chunk_count": len(chunks),
            },
            chunks=chunks,
        )

    def load_from_directory(
        self, target_dir: Path | str, relative_to: Path | None = None
    ) -> list[DocumentPayload]:
        """Recursively scan `target_dir` for `.py` files outside excluded directories."""
        base_path = Path(target_dir)
        if not base_path.exists() or not base_path.is_dir():
            raise FileNotFoundError(f"Code directory not found: {base_path}")

        root_for_paths = Path(relative_to) if relative_to is not None else base_path
        documents: list[DocumentPayload] = []

        for py_file in sorted(base_path.rglob("*.py")):
            rel_parts = py_file.relative_to(base_path).parts
            if any(part in EXCLUDED_DIR_NAMES for part in rel_parts[:-1]):
                continue
            payload = self.parse_file(py_file, relative_to=root_for_paths)
            if payload is not None:
                documents.append(payload)

        return documents
