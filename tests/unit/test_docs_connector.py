"""Unit tests for DocsMarkdownConnector.

Verifies document parsing, SHA-256 hash generation, and metadata attachment.
"""

from pathlib import Path

from ingest.connectors.docs_md import DocsMarkdownConnector, compute_sha256


def test_docs_connector_parse_file(tmp_path: Path):
    """Verify single file parsing with relative path and metadata."""
    doc_file = tmp_path / "tutorial" / "response-model.md"
    doc_file.parent.mkdir(parents=True, exist_ok=True)
    content = "# Response Model\n\nDeclare return types using response_model."
    doc_file.write_text(content, encoding="utf-8")

    connector = DocsMarkdownConnector(commit_sha="0.115.6")
    payload = connector.parse_file(doc_file, relative_to=tmp_path)

    assert payload.source_type == "doc"
    assert payload.acl_level == "public"
    assert payload.content_hash == compute_sha256(content)
    assert len(payload.chunks) == 1
    assert payload.chunks[0].heading_path == "Response Model"
    assert payload.meta["commit_sha"] == "0.115.6"


def test_docs_connector_directory_scan(tmp_path: Path):
    """Verify scanning directory for multiple markdown files."""
    (tmp_path / "page1.md").write_text("# Page 1\n\nContent 1", encoding="utf-8")
    (tmp_path / "page2.md").write_text("# Page 2\n\nContent 2", encoding="utf-8")

    connector = DocsMarkdownConnector()
    docs = connector.load_from_directory(tmp_path)

    assert len(docs) == 2
    urls = [d.url for d in docs]
    assert any("page1" in u for u in urls)
    assert any("page2" in u for u in urls)
