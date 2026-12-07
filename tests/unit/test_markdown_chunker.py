"""Unit tests for MarkdownChunker.

Verifies heading hierarchy breadcrumbs, code block preservation,
and table handling.
"""

from ingest.chunkers.markdown import MarkdownChunker


def test_heading_hierarchy_breadcrumbs():
    """Verify that headings h1->h2->h3 generate the proper breadcrumbs."""
    markdown_content = """# Tutorial

Introduction to the tutorial.

## Path Parameters

Path parameters allow variable routes.

### Order Matters

Ensure fixed routes are declared before variable routes.
"""
    chunker = MarkdownChunker(max_chars=500)
    chunks = chunker.chunk(markdown_content)

    assert len(chunks) == 3
    assert chunks[0].heading_path == "Tutorial"
    assert chunks[0].content.startswith("# Tutorial\n\nIntroduction to the tutorial.")

    assert chunks[1].heading_path == "Tutorial > Path Parameters"
    assert "Path parameters allow variable routes." in chunks[1].content

    assert chunks[2].heading_path == "Tutorial > Path Parameters > Order Matters"
    assert "Ensure fixed routes are declared" in chunks[2].content


def test_code_blocks_preserved_intact():
    """Verify that code blocks containing '#' are not split or treated as headings."""
    markdown_content = """# Code Example

Here is Python code:

```python
# This is a comment inside code block, not a markdown heading
def get_user(user_id: int):
    # Another comment
    return {"user_id": user_id}
```

Text following the code block.
"""
    chunker = MarkdownChunker(max_chars=1000)
    chunks = chunker.chunk(markdown_content)

    assert len(chunks) == 1
    assert "def get_user(user_id: int):" in chunks[0].content
    assert "# This is a comment inside code block" in chunks[0].content
    assert chunks[0].heading_path == "Code Example"


def test_markdown_tables_preserved():
    """Verify markdown tables remain intact within chunks."""
    markdown_content = """# Parameter Reference

| Parameter | Type | Required |
|---|---|---|
| id | int | True |
| q | str | False |

Note on parameters.
"""
    chunker = MarkdownChunker(max_chars=1000)
    chunks = chunker.chunk(markdown_content)

    assert len(chunks) == 1
    assert "| Parameter | Type | Required |" in chunks[0].content
    assert "| id | int | True |" in chunks[0].content
