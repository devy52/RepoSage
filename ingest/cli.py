"""Corpus Ingestion CLI.

Purpose:
    Command-line interface to orchestrate FastAPI Markdown documentation and
    AST-chunked Python source code fetching, parsing, dense embedding, and
    idempotent database loading. Issues and Discussions are intentionally
    excluded here until the docs + source-code knowledge base is verified.

Usage:
    python -m ingest.cli --repo-dir data/fastapi_repo --commit-sha 0.115.6
    python -m ingest.cli --docs-dir <path> [--code-dir <path>] [--commit-sha <sha>]
"""

import argparse
import json
import logging
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from db.models import Chunk, Document
from db.session import SessionLocal
from ingest.connectors.docs_md import (
    DEFAULT_FASTAPI_COMMIT,
    DocsMarkdownConnector,
    DocumentPayload,
)
from ingest.connectors.python_code import PythonCodeConnector
from ingest.embed import EmbedderClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("reposage-ingest")

DEFAULT_DOCS_SUBDIR: str = "docs/en/docs"
DEFAULT_CODE_SUBDIR: str = "fastapi"


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="RepoSage Docs + Code Ingestion CLI")
    parser.add_argument(
        "--repo-dir",
        type=str,
        default=None,
        help="Path to cloned FastAPI repository root (auto-locates docs/en/docs and fastapi/).",
    )
    parser.add_argument(
        "--docs-dir",
        type=str,
        default=None,
        help="Path to directory containing FastAPI markdown documentation.",
    )
    parser.add_argument(
        "--code-dir",
        type=str,
        default=None,
        help="Path to directory containing FastAPI Python source files.",
    )
    parser.add_argument(
        "--commit-sha",
        type=str,
        default=DEFAULT_FASTAPI_COMMIT,
        help="Pinned commit SHA or tag for corpus versioning.",
    )
    parser.add_argument(
        "--acl-level",
        type=str,
        default="public",
        help="ACL visibility tag stored on ingested documents and chunks (default: public).",
    )
    parser.add_argument(
        "--manifest-out",
        type=str,
        default="data/corpus_manifest.json",
        help="Output path for the corpus snapshot manifest.",
    )
    parser.add_argument(
        "--skip-embeddings",
        action="store_true",
        help="Store document/chunk records and FTS metadata without dense embeddings.",
    )
    return parser.parse_args()


def _resolve_source_dirs(
    docs_dir: Path | str | None,
    code_dir: Path | str | None,
    repo_dir: Path | str | None,
) -> tuple[Path | None, Path | None, Path | None]:
    """Resolve explicit or repo-relative docs and source directories."""
    repo_root = Path(repo_dir) if repo_dir else None
    if repo_root is not None and not repo_root.exists():
        raise FileNotFoundError(f"Repository directory does not exist: {repo_root}")

    resolved_docs = Path(docs_dir) if docs_dir else None
    if resolved_docs is None and repo_root is not None:
        candidate_docs = repo_root / DEFAULT_DOCS_SUBDIR
        if candidate_docs.exists():
            resolved_docs = candidate_docs

    resolved_code = Path(code_dir) if code_dir else None
    if resolved_code is None and repo_root is not None:
        candidate_code = repo_root / DEFAULT_CODE_SUBDIR
        if candidate_code.exists():
            resolved_code = candidate_code

    if resolved_docs is not None and not resolved_docs.exists():
        raise FileNotFoundError(f"Documentation directory does not exist: {resolved_docs}")
    if resolved_code is not None and not resolved_code.exists():
        raise FileNotFoundError(f"Code directory does not exist: {resolved_code}")

    return resolved_docs, resolved_code, repo_root


def _build_chunk_meta(doc_payload: DocumentPayload, chunk_data: Any) -> dict[str, Any]:
    """Assemble standardized provenance metadata for a persisted chunk."""
    chunk_meta: dict[str, Any] = {
        "file_path": doc_payload.path,
        "source_path": doc_payload.path,
        "section": chunk_data.heading_path,
        "heading_path": chunk_data.heading_path,
        "acl_level": doc_payload.acl_level,
        "source_type": doc_payload.source_type,
        "chunk_index": chunk_data.chunk_index,
        "url": doc_payload.url,
    }
    raw_chunk_meta = getattr(chunk_data, "metadata", {}) or {}
    for key in ("symbol_type", "start_line", "end_line"):
        if key in raw_chunk_meta:
            chunk_meta[key] = raw_chunk_meta[key]
    return chunk_meta


def run_ingestion(
    docs_dir: Path | str | None = None,
    commit_sha: str = DEFAULT_FASTAPI_COMMIT,
    manifest_out: Path | str = "data/corpus_manifest.json",
    *,
    code_dir: Path | str | None = None,
    repo_dir: Path | str | None = None,
    acl_level: str = "public",
    skip_embeddings: bool = False,
    embedder: EmbedderClient | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> dict[str, Any]:
    """Execute end-to-end docs + AST source-code ingestion (excluding issues/discussions).

    Args:
        docs_dir: Optional directory containing Markdown documentation files.
        commit_sha: Pinned commit SHA or tag for provenance URLs and manifest.
        manifest_out: Filepath to save the corpus manifest JSON.
        code_dir: Optional directory containing Python source files to AST-chunk.
        repo_dir: Optional repository root used to resolve `docs/en/docs` and `fastapi/`.
        acl_level: ACL visibility tag assigned to ingested documents and chunks.
        skip_embeddings: When True, leave `Chunk.embedding` null (FTS/metadata-only load).
        embedder: Optional injected `EmbedderClient` instance for testing.
        session_factory: Callable returning a SQLAlchemy `Session`.

    Returns:
        Manifest summary dictionary.
    """
    resolved_docs, resolved_code, repo_root = _resolve_source_dirs(docs_dir, code_dir, repo_dir)
    if resolved_docs is None and resolved_code is None:
        raise ValueError("Provide at least one of --repo-dir, --docs-dir, or --code-dir.")

    doc_payloads: list[DocumentPayload] = []
    code_payloads: list[DocumentPayload] = []

    if resolved_docs is not None:
        logger.info("Scanning and parsing Markdown docs from: %s", resolved_docs)
        docs_connector = DocsMarkdownConnector(commit_sha=commit_sha, acl_level=acl_level)
        doc_payloads = docs_connector.load_from_directory(resolved_docs)
        logger.info("Discovered %d documentation files.", len(doc_payloads))

    if resolved_code is not None:
        logger.info("Scanning and AST-chunking Python source from: %s", resolved_code)
        code_relative_to = repo_root if repo_root is not None else resolved_code.parent
        code_connector = PythonCodeConnector(commit_sha=commit_sha, acl_level=acl_level)
        code_payloads = code_connector.load_from_directory(
            resolved_code, relative_to=code_relative_to
        )
        logger.info("Discovered %d Python source files.", len(code_payloads))

    documents = [*doc_payloads, *code_payloads]
    active_embedder = None if skip_embeddings else (embedder or EmbedderClient())
    db = session_factory()

    total_chunks_loaded = 0
    skipped_docs = 0
    new_docs = 0

    try:
        for doc_payload in documents:
            existing_doc = (
                db.query(Document).filter(Document.content_hash == doc_payload.content_hash).first()
            )
            if existing_doc is not None:
                skipped_docs += 1
                continue

            doc_record = Document(
                source_type=doc_payload.source_type,
                url=doc_payload.url,
                acl_level=doc_payload.acl_level,
                meta=doc_payload.meta,
                content_hash=doc_payload.content_hash,
            )
            db.add(doc_record)
            db.flush()

            chunk_texts = [c.content for c in doc_payload.chunks]
            embeddings = (
                active_embedder.embed_texts(chunk_texts)
                if active_embedder is not None and chunk_texts
                else []
            )

            for idx, chunk_data in enumerate(doc_payload.chunks):
                chunk_record = Chunk(
                    document_id=doc_record.id,
                    content=chunk_data.content,
                    embedding=embeddings[idx] if idx < len(embeddings) else None,
                    acl_level=doc_payload.acl_level,
                    meta=_build_chunk_meta(doc_payload, chunk_data),
                )
                db.add(chunk_record)
                total_chunks_loaded += 1

            new_docs += 1
            db.commit()

        logger.info(
            "Ingestion complete: %d new docs loaded (%d docs, %d code), %d chunks, %d skipped.",
            new_docs,
            len(doc_payloads),
            len(code_payloads),
            total_chunks_loaded,
            skipped_docs,
        )
    except Exception as exc:
        db.rollback()
        logger.error("Ingestion failed: %s", exc)
        raise
    finally:
        db.close()

    manifest: dict[str, Any] = {
        "commit_sha": commit_sha,
        "timestamp": datetime.now(UTC).isoformat(),
        "acl_level": acl_level,
        "embeddings_generated": not skip_embeddings,
        "docs_documents": len(doc_payloads),
        "code_documents": len(code_payloads),
        "total_documents": len(documents),
        "new_documents_loaded": new_docs,
        "skipped_documents": skipped_docs,
        "total_chunks_loaded": total_chunks_loaded,
        "issues_ingested": False,
        "discussions_ingested": False,
    }

    out_path = Path(manifest_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("Saved corpus snapshot manifest to: %s", out_path)

    return manifest


def main() -> None:
    """CLI entry point."""
    args = parse_args()
    if not (args.repo_dir or args.docs_dir or args.code_dir):
        logger.error("Specify --repo-dir, --docs-dir, and/or --code-dir.")
        sys.exit(1)

    try:
        run_ingestion(
            docs_dir=args.docs_dir,
            code_dir=args.code_dir,
            repo_dir=args.repo_dir,
            commit_sha=args.commit_sha,
            acl_level=args.acl_level,
            manifest_out=args.manifest_out,
            skip_embeddings=args.skip_embeddings,
        )
    except Exception as exc:
        logger.error("Ingestion process aborted: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
