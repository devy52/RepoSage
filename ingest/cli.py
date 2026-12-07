"""Corpus Ingestion CLI.

Purpose:
    Command-line interface to orchestrate document fetching, parsing,
    chunking, dense embedding, and idempotent database loading.
    Outputs a versioned corpus snapshot manifest for evaluation reproducibility.

Usage:
    python -m ingest.cli [--docs-dir <path>] [--commit-sha <sha>]
"""

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from db.models import Chunk, Document
from db.session import SessionLocal
from ingest.connectors.docs_md import DEFAULT_FASTAPI_COMMIT, DocsMarkdownConnector
from ingest.embed import EmbedderClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("reposage-ingest")


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="RepoSage Documentation Ingestion CLI")
    parser.add_argument(
        "--docs-dir",
        type=str,
        default=None,
        help="Path to directory containing FastAPI markdown documentation.",
    )
    parser.add_argument(
        "--commit-sha",
        type=str,
        default=DEFAULT_FASTAPI_COMMIT,
        help="Pinned commit SHA for documentation versioning.",
    )
    parser.add_argument(
        "--manifest-out",
        type=str,
        default="data/corpus_manifest.json",
        help="Output path for the corpus snapshot manifest.",
    )
    return parser.parse_args()


def run_ingestion(
    docs_dir: Path | str,
    commit_sha: str = DEFAULT_FASTAPI_COMMIT,
    manifest_out: Path | str = "data/corpus_manifest.json",
) -> dict:
    """Execute the end-to-end documentation ingestion pipeline.

    Args:
        docs_dir: Path to directory containing Markdown docs.
        commit_sha: Pinned commit SHA.
        manifest_out: Filepath to save the corpus manifest.

    Returns:
        Manifest summary dictionary.
    """
    path = Path(docs_dir)
    if not path.exists():
        raise FileNotFoundError(f"Documentation directory does not exist: {path}")

    logger.info("Scanning and parsing docs from: %s", path)
    connector = DocsMarkdownConnector(commit_sha=commit_sha)
    documents = connector.load_from_directory(path)
    logger.info("Discovered %d documentation files.", len(documents))

    embedder = EmbedderClient()
    db = SessionLocal()

    total_chunks_loaded = 0
    skipped_docs = 0
    new_docs = 0

    try:
        for doc_payload in documents:
            # Idempotency check: see if document with identical content_hash already exists
            existing_doc = (
                db.query(Document).filter(Document.content_hash == doc_payload.content_hash).first()
            )

            if existing_doc:
                skipped_docs += 1
                continue

            # Insert Document record
            doc_record = Document(
                source_type=doc_payload.source_type,
                url=doc_payload.url,
                acl_level=doc_payload.acl_level,
                meta=doc_payload.meta,
                content_hash=doc_payload.content_hash,
            )
            db.add(doc_record)
            db.flush()  # Generate doc_record.id

            # Generate embeddings for all chunks in batch
            chunk_texts = [c.content for c in doc_payload.chunks]
            embeddings = embedder.embed_texts(chunk_texts) if chunk_texts else []

            # Insert Chunk records
            for i, chunk_data in enumerate(doc_payload.chunks):
                chunk_record = Chunk(
                    document_id=doc_record.id,
                    content=chunk_data.content,
                    embedding=embeddings[i] if i < len(embeddings) else None,
                    acl_level=doc_payload.acl_level,
                    meta={
                        "source_path": doc_payload.path,
                        "heading_path": chunk_data.heading_path,
                        "chunk_index": chunk_data.chunk_index,
                        "url": doc_payload.url,
                    },
                )
                db.add(chunk_record)
                total_chunks_loaded += 1

            new_docs += 1
            db.commit()

        logger.info(
            "Ingestion complete: %d new docs loaded, %d chunks created, %d skipped (idempotent).",
            new_docs,
            total_chunks_loaded,
            skipped_docs,
        )

    except Exception as e:
        db.rollback()
        logger.error("Ingestion failed: %s", e)
        raise
    finally:
        db.close()

    # Create corpus snapshot manifest
    manifest = {
        "commit_sha": commit_sha,
        "timestamp": datetime.now(UTC).isoformat(),
        "total_documents": len(documents),
        "new_documents_loaded": new_docs,
        "skipped_documents": skipped_docs,
        "total_chunks_loaded": total_chunks_loaded,
    }

    out_path = Path(manifest_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("Saved corpus snapshot manifest to: %s", out_path)

    return manifest


def main() -> None:
    """CLI entry point."""
    args = parse_args()
    if not args.docs_dir:
        logger.error("Please specify --docs-dir pointing to markdown files.")
        sys.exit(1)

    try:
        run_ingestion(
            docs_dir=args.docs_dir,
            commit_sha=args.commit_sha,
            manifest_out=args.manifest_out,
        )
    except Exception as e:
        logger.error("Ingestion process aborted: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
