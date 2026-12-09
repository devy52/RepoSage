"""AST-Based Python Source Code Chunker Module.

Purpose:
    Parses Python source files with stdlib `ast` into function, async function,
    class, and method chunks preserving decorators, signatures, docstrings,
    and line spans for precise code retrieval and citation.

Architecture Fit:
    Located in `ingest/chunkers/python_ast.py`. Used by
    `ingest/connectors/python_code.py` and `ingest/cli.py`.
"""

import ast
from dataclasses import dataclass, field
from typing import Any

# Chunk size bounds matching MarkdownChunker defaults for uniform retrieval density.
DEFAULT_MAX_CODE_CHUNK_CHARS: int = 1500
_AST_TOP_LEVEL_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass
class CodeChunk:
    """Represents a semantic chunk extracted from Python source via AST."""

    content: str
    symbol_path: str
    symbol_type: str
    start_line: int
    end_line: int
    chunk_index: int
    char_count: int
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def heading_path(self) -> str:
        """Expose `symbol_path` under the shared `heading_path` interface."""
        return self.symbol_path


def _node_start_line(node: ast.AST) -> int:
    """Return the first line of `node`, including its earliest decorator if any."""
    decorators = getattr(node, "decorator_list", ())
    lineno = getattr(node, "lineno", 1)
    if decorators:
        return min(int(lineno), *(int(dec.lineno) for dec in decorators))
    return int(lineno)


def _node_end_line(node: ast.AST, fallback: int) -> int:
    """Return the inclusive 1-based end line of `node`."""
    end_lineno = getattr(node, "end_lineno", None)
    if end_lineno is not None:
        return int(end_lineno)
    return fallback


class PythonASTChunker:
    """Structure-aware Python chunker using `ast` symbol boundaries."""

    def __init__(self, max_chars: int = DEFAULT_MAX_CODE_CHUNK_CHARS) -> None:
        """Initialize the AST chunker with a soft maximum chunk character target."""
        if max_chars <= 0:
            raise ValueError("max_chars must be a positive integer.")
        self.max_chars = max_chars

    def chunk(self, source: str, source_path: str = "") -> list[CodeChunk]:
        """Parse Python source into function/class/method-level chunks.

        Args:
            source: Raw Python source text.
            source_path: Relative repository path used in chunk headers and symbol paths.

        Returns:
            Ordered list of `CodeChunk` records; empty list for blank files.
        """
        if not source or not source.strip():
            return []

        lines = source.splitlines()
        label = source_path or "<module>"

        try:
            tree = ast.parse(source)
        except SyntaxError:
            # Never abort corpus ingestion on an unparseable or template .py file.
            return self._emit_line_windows(
                lines=lines,
                base_start_line=1,
                source_path=label,
                symbol_path=f"{label} > <module>",
                symbol_type="module_raw",
                starting_index=0,
            )

        top_symbols = [node for node in tree.body if isinstance(node, _AST_TOP_LEVEL_TYPES)]
        if not top_symbols:
            return self._emit_line_windows(
                lines=lines,
                base_start_line=1,
                source_path=label,
                symbol_path=f"{label} > <module>",
                symbol_type="module",
                starting_index=0,
            )

        chunks: list[CodeChunk] = []

        # Preserve module preamble (docstring / constants / imports) when non-trivial.
        first_sym_line = _node_start_line(top_symbols[0])
        if first_sym_line > 1:
            preamble_lines = lines[: first_sym_line - 1]
            if "\n".join(preamble_lines).strip():
                chunks.extend(
                    self._emit_line_windows(
                        lines=preamble_lines,
                        base_start_line=1,
                        source_path=label,
                        symbol_path=f"{label} > <module>",
                        symbol_type="module",
                        starting_index=len(chunks),
                    )
                )

        for node in top_symbols:
            chunks.extend(self._chunk_top_level_node(node, lines, label, len(chunks)))

        return chunks

    def _chunk_top_level_node(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        lines: list[str],
        source_path: str,
        starting_index: int,
    ) -> list[CodeChunk]:
        """Convert a top-level class or function node into one or more CodeChunks."""
        start_line = _node_start_line(node)
        end_line = _node_end_line(node, start_line)
        node_lines = lines[start_line - 1 : end_line]
        symbol_path = f"{source_path} > {node.name}"

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return self._emit_line_windows(
                lines=node_lines,
                base_start_line=start_line,
                source_path=source_path,
                symbol_path=symbol_path,
                symbol_type="function",
                starting_index=starting_index,
            )

        methods = [
            child
            for child in node.body
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        full_text = self._format_block(source_path, symbol_path, start_line, end_line, node_lines)
        if len(full_text) <= self.max_chars or not methods:
            return self._emit_line_windows(
                lines=node_lines,
                base_start_line=start_line,
                source_path=source_path,
                symbol_path=symbol_path,
                symbol_type="class",
                starting_index=starting_index,
            )

        # Large class: emit class signature/docstring header followed by per-method chunks.
        chunks: list[CodeChunk] = []
        first_method_line = _node_start_line(methods[0])
        if first_method_line > start_line:
            header_end = first_method_line - 1
            header_lines = lines[start_line - 1 : header_end]
            if "\n".join(header_lines).strip():
                chunks.extend(
                    self._emit_line_windows(
                        lines=header_lines,
                        base_start_line=start_line,
                        source_path=source_path,
                        symbol_path=symbol_path,
                        symbol_type="class_header",
                        starting_index=starting_index + len(chunks),
                    )
                )

        for method in methods:
            m_start = _node_start_line(method)
            m_end = _node_end_line(method, m_start)
            m_lines = lines[m_start - 1 : m_end]
            chunks.extend(
                self._emit_line_windows(
                    lines=m_lines,
                    base_start_line=m_start,
                    source_path=source_path,
                    symbol_path=f"{source_path} > {node.name}.{method.name}",
                    symbol_type="method",
                    starting_index=starting_index + len(chunks),
                )
            )

        return chunks

    def _emit_line_windows(
        self,
        lines: list[str],
        base_start_line: int,
        source_path: str,
        symbol_path: str,
        symbol_type: str,
        starting_index: int,
    ) -> list[CodeChunk]:
        """Emit one chunk if within `max_chars`, or split cleanly on line boundaries."""
        if not lines or not "\n".join(lines).strip():
            return []

        end_line = base_start_line + len(lines) - 1
        single_text = self._format_block(source_path, symbol_path, base_start_line, end_line, lines)
        if len(single_text) <= self.max_chars:
            return [
                self._make_chunk(
                    content=single_text,
                    source_path=source_path,
                    symbol_path=symbol_path,
                    symbol_type=symbol_type,
                    start_line=base_start_line,
                    end_line=end_line,
                    chunk_index=starting_index,
                )
            ]

        chunks: list[CodeChunk] = []
        cursor = 0
        while cursor < len(lines):
            window_lines: list[str] = []
            win_start = base_start_line + cursor

            while cursor < len(lines):
                candidate = [*window_lines, lines[cursor]]
                win_end = base_start_line + cursor
                formatted = self._format_block(
                    source_path, symbol_path, win_start, win_end, candidate
                )
                if window_lines and len(formatted) > self.max_chars:
                    break
                window_lines = candidate
                cursor += 1
                # Guard against a single line longer than max_chars by making progress.
                if len(formatted) > self.max_chars:
                    break

            win_end = win_start + len(window_lines) - 1
            text = self._format_block(source_path, symbol_path, win_start, win_end, window_lines)
            if text.strip():
                chunks.append(
                    self._make_chunk(
                        content=text,
                        source_path=source_path,
                        symbol_path=symbol_path,
                        symbol_type=symbol_type,
                        start_line=win_start,
                        end_line=win_end,
                        chunk_index=starting_index + len(chunks),
                    )
                )

        return chunks

    @staticmethod
    def _format_block(
        source_path: str,
        symbol_path: str,
        start_line: int,
        end_line: int,
        lines: list[str],
    ) -> str:
        """Render a provenance header line followed by raw Python source lines."""
        header = f"# File: {source_path} | Symbol: {symbol_path} (L{start_line}-L{end_line})"
        body = "\n".join(lines).rstrip()
        return f"{header}\n{body}" if body else header

    @staticmethod
    def _make_chunk(
        content: str,
        source_path: str,
        symbol_path: str,
        symbol_type: str,
        start_line: int,
        end_line: int,
        chunk_index: int,
    ) -> CodeChunk:
        """Build a CodeChunk with standardized metadata."""
        return CodeChunk(
            content=content,
            symbol_path=symbol_path,
            symbol_type=symbol_type,
            start_line=start_line,
            end_line=end_line,
            chunk_index=chunk_index,
            char_count=len(content),
            metadata={
                "source_path": source_path,
                "symbol_path": symbol_path,
                "symbol_type": symbol_type,
                "start_line": start_line,
                "end_line": end_line,
            },
        )
