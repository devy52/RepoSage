"""Unit tests for unified docs + AST code ingestion CLI (`ingest/cli.py`)."""

import json
import uuid
from pathlib import Path
from typing import Any

from db.models import Chunk, Document
from ingest.cli import run_ingestion


class _FakeQuery:
    """Minimal query stub supporting `.filter(...).first()` for idempotency checks."""

    def __init__(self, existing_hashes: set[str], docs_by_hash: dict[str, Document]) -> None:
        self._existing_hashes = existing_hashes
        self._docs_by_hash = docs_by_hash
        self._target_hash: str | None = None

    def filter(self, criterion: Any) -> "_FakeQuery":
        right = getattr(criterion, "right", None)
        self._target_hash = getattr(right, "value", None)
        return self

    def first(self) -> Document | None:
        if self._target_hash and self._target_hash in self._existing_hashes:
            return self._docs_by_hash[self._target_hash]
        return None


class _FakeSession:
    """In-memory SQLAlchemy Session test double recording Document and Chunk rows."""

    def __init__(self, store: dict[str, Any]) -> None:
        self.store = store
        self._pending: list[Any] = []

    def query(self, model: Any) -> _FakeQuery:
        assert model is Document
        return _FakeQuery(self.store["hashes"], self.store["docs_by_hash"])

    def add(self, obj: Any) -> None:
        self._pending.append(obj)

    def flush(self) -> None:
        for obj in self._pending:
            if isinstance(obj, Document) and obj.id is None:
                obj.id = uuid.uuid4()

    def commit(self) -> None:
        for obj in self._pending:
            if isinstance(obj, Document):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.store["hashes"].add(obj.content_hash)
                self.store["docs_by_hash"][obj.content_hash] = obj
                self.store["docs"].append(obj)
            elif isinstance(obj, Chunk):
                self.store["chunks"].append(obj)
        self._pending.clear()

    def rollback(self) -> None:
        self._pending.clear()

    def close(self) -> None:
        return None


class _FakeEmbedder:
    """Deterministic 384-d embedder double."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.01] * 384 for _ in texts]


def test_run_ingestion_docs_and_code_idempotent(tmp_path: Path):
    """Verify docs + AST code ingestion stores metadata/embeddings and is idempotent."""
    repo_dir = tmp_path / "fastapi_repo"
    docs_dir = repo_dir / "docs" / "en" / "docs" / "tutorial"
    code_dir = repo_dir / "fastapi"
    docs_dir.mkdir(parents=True)
    code_dir.mkdir(parents=True)

    (docs_dir / "depends.md").write_text(
        "# Dependencies\n\nFastAPI has a powerful dependency injection system.",
        encoding="utf-8",
    )
    (code_dir / "params.py").write_text(
        "class Depends:\n"
        '    """Dependency marker."""\n\n'
        "    def __init__(self, dependency=None):\n"
        "        self.dependency = dependency\n",
        encoding="utf-8",
    )

    store: dict[str, Any] = {"hashes": set(), "docs_by_hash": {}, "docs": [], "chunks": []}
    manifest_path = tmp_path / "corpus_manifest.json"

    first = run_ingestion(
        repo_dir=repo_dir,
        commit_sha="0.115.6",
        manifest_out=manifest_path,
        embedder=_FakeEmbedder(),  # type: ignore[arg-type]
        session_factory=lambda: _FakeSession(store),  # type: ignore[return-value]
    )

    assert first["docs_documents"] == 1
    assert first["code_documents"] == 1
    assert first["new_documents_loaded"] == 2
    assert first["skipped_documents"] == 0
    assert first["issues_ingested"] is False
    assert first["discussions_ingested"] is False
    assert first["total_chunks_loaded"] == len(store["chunks"])

    source_types = {doc.source_type for doc in store["docs"]}
    assert source_types == {"doc", "code_doc"}

    code_chunks = [c for c in store["chunks"] if c.meta["source_type"] == "code_doc"]
    assert len(code_chunks) >= 1
    assert code_chunks[0].acl_level == "public"
    assert code_chunks[0].meta["file_path"] == "fastapi/params.py"
    assert "Depends" in code_chunks[0].meta["section"]
    assert len(code_chunks[0].embedding) == 384

    # Re-running against same store must skip both documents idempotently.
    second = run_ingestion(
        repo_dir=repo_dir,
        commit_sha="0.115.6",
        manifest_out=manifest_path,
        embedder=_FakeEmbedder(),  # type: ignore[arg-type]
        session_factory=lambda: _FakeSession(store),  # type: ignore[return-value]
    )
    assert second["new_documents_loaded"] == 0
    assert second["skipped_documents"] == 2
    assert second["total_chunks_loaded"] == 0

    saved_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert saved_manifest["commit_sha"] == "0.115.6"
