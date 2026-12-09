"""Unit tests for PythonASTChunker and PythonCodeConnector."""

from pathlib import Path

from ingest.chunkers.python_ast import PythonASTChunker
from ingest.connectors.python_code import PythonCodeConnector


def test_python_ast_chunker_functions_and_decorators():
    """Top-level sync/async functions include decorators and accurate symbol spans."""
    source = (
        "DEFAULT_TIMEOUT = 5\n\n"
        "@cached\n"
        "def sync_helper(x: int) -> int:\n"
        '    """Double x."""\n'
        "    return x * 2\n\n"
        "async def async_fetch(name: str) -> str:\n"
        "    return name.strip()\n"
    )
    chunker = PythonASTChunker(max_chars=1500)
    chunks = chunker.chunk(source, source_path="fastapi/helpers.py")

    symbol_types = [c.symbol_type for c in chunks]
    symbol_paths = [c.symbol_path for c in chunks]
    assert "module" in symbol_types
    assert "fastapi/helpers.py > sync_helper" in symbol_paths
    assert "fastapi/helpers.py > async_fetch" in symbol_paths

    sync_chunk = next(c for c in chunks if c.symbol_path.endswith("sync_helper"))
    assert "@cached" in sync_chunk.content
    assert sync_chunk.start_line == 3
    assert sync_chunk.end_line == 6
    assert sync_chunk.heading_path == "fastapi/helpers.py > sync_helper"


def test_python_ast_chunker_splits_large_class_by_method():
    """Oversized classes split into a class_header plus individual method chunks."""
    method_body = "        value = 'x' * 40\n" * 6
    source = (
        "class RouterEngine:\n"
        '    """Handles routing."""\n'
        "    version = 1\n\n"
        "    def register(self, path: str) -> None:\n"
        f"{method_body}\n"
        "    async def dispatch(self, path: str) -> str:\n"
        f"{method_body}\n"
        "        return path\n"
    )
    chunker = PythonASTChunker(max_chars=260)
    chunks = chunker.chunk(source, source_path="fastapi/routing.py")

    assert any(c.symbol_type == "class_header" for c in chunks)
    assert any(c.symbol_path == "fastapi/routing.py > RouterEngine.register" for c in chunks)
    assert any(c.symbol_path == "fastapi/routing.py > RouterEngine.dispatch" for c in chunks)
    assert all(c.symbol_type != "class" for c in chunks)


def test_python_ast_chunker_syntax_error_and_blank_files():
    """SyntaxError falls back safely to module_raw; blank files return empty list."""
    chunker = PythonASTChunker(max_chars=1500)
    assert chunker.chunk("   \n\t\n", source_path="fastapi/empty.py") == []

    bad_chunks = chunker.chunk("def broken(:\n    pass\n", source_path="fastapi/broken.py")
    assert len(bad_chunks) == 1
    assert bad_chunks[0].symbol_type == "module_raw"
    assert bad_chunks[0].symbol_path == "fastapi/broken.py > <module>"


def test_python_code_connector_metadata_and_unique_hashes(tmp_path: Path):
    """Connector skips excluded directories, attaches metadata, and avoids hash collisions."""
    pkg = tmp_path / "fastapi"
    sub = pkg / "subpkg"
    tests_dir = pkg / "tests"
    sub.mkdir(parents=True)
    tests_dir.mkdir(parents=True)

    (pkg / "__init__.py").write_text('"""FastAPI pkg."""\n', encoding="utf-8")
    (sub / "__init__.py").write_text('"""FastAPI pkg."""\n', encoding="utf-8")
    (pkg / "app.py").write_text("class FastAPI:\n    pass\n", encoding="utf-8")
    (tests_dir / "test_ignored.py").write_text("def test_x():\n    pass\n", encoding="utf-8")

    connector = PythonCodeConnector(commit_sha="0.115.6", acl_level="public")
    docs = connector.load_from_directory(pkg, relative_to=tmp_path)

    paths = [d.path for d in docs]
    assert paths == ["fastapi/__init__.py", "fastapi/app.py", "fastapi/subpkg/__init__.py"]
    assert all(d.source_type == "code_doc" for d in docs)
    assert all(d.acl_level == "public" for d in docs)

    # Identical content across different __init__.py files must not collide on content_hash.
    init_hashes = [d.content_hash for d in docs if d.path.endswith("__init__.py")]
    assert len(set(init_hashes)) == 2

    app_doc = next(d for d in docs if d.path == "fastapi/app.py")
    assert app_doc.url == "https://github.com/fastapi/fastapi/blob/0.115.6/fastapi/app.py"
    assert app_doc.meta["file_path"] == "fastapi/app.py"
    assert app_doc.meta["language"] == "python"
