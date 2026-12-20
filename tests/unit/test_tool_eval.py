"""Unit tests for Tool-Selection Evaluation Metrics and Golden Tool Cases.

Verifies Pydantic tool argument validation, state allowlist checks, violation
reporting, and evaluation across all 15 cases in evals/golden/tool_cases.jsonl.
"""

from pathlib import Path

from evals.metrics.tools import (
    ToolCallTrace,
    compute_tool_selection_accuracy,
    evaluate_tool_cases,
    load_tool_cases,
    validate_tool_args,
)


def test_validate_tool_args_checks_pydantic_models():
    """Verify Pydantic schema validation across all registered agent tools."""
    assert validate_tool_args("search_docs", {"query": "FastAPI Depends", "top_k": 5}) is True
    assert validate_tool_args("search_issues", {"query": "422 error", "state": "closed"}) is True
    assert (
        validate_tool_args(
            "draft_reply",
            {
                "question": "How to fix?",
                "tenant_id": "maintainer",
                "evidence_chunks": [
                    {
                        "chunk_id": "chunk-1",
                        "document_id": "doc-1",
                        "content": "Fix details.",
                        "score": 0.9,
                        "acl_level": "public",
                    }
                ],
            },
        )
        is True
    )
    assert (
        validate_tool_args(
            "create_draft_comment",
            {
                "tool_call_id": "tc-1",
                "target_repo": "user/sandbox",
                "issue_number": 10,
                "body": "Comment body",
                "tenant_id": "maintainer",
                "cited_chunk_ids": ["chunk-1"],
            },
        )
        is True
    )

    assert validate_tool_args("search_docs", {"query": "   ", "top_k": 5}) is False
    assert validate_tool_args("search_docs", {"query": "ok", "top_k": 99}) is False
    assert validate_tool_args("search_issues", {"query": "ok", "state": "merged"}) is False
    assert validate_tool_args("draft_reply", {"question": "ok", "evidence_chunks": []}) is False
    assert validate_tool_args("unknown_tool", {"query": "ok"}) is False


def test_tool_selection_accuracy_passing_and_violation_cases():
    """Verify passing score and violation detection for missing, invalid, or disallowed calls."""
    passing = compute_tool_selection_accuracy(
        case_id="T-PASS",
        observed_calls=[
            ToolCallTrace(
                tool="search_docs",
                state="Retrieving",
                args={"query": "path params", "role": "community"},
            )
        ],
        expected_tools=["search_docs"],
        forbidden_tools=["create_draft_comment"],
    )
    assert passing.score == 1.0
    assert passing.violations == []

    missing = compute_tool_selection_accuracy(
        case_id="T-MISS",
        observed_calls=[],
        expected_tools=["search_docs"],
    )
    assert missing.score == 0.0
    assert missing.correct_tools is False

    invalid_args = compute_tool_selection_accuracy(
        case_id="T-ARGS",
        observed_calls=[ToolCallTrace(tool="search_docs", state="Retrieving", args={"query": ""})],
        expected_tools=["search_docs"],
    )
    assert invalid_args.score == 0.0
    assert invalid_args.args_valid is False

    disallowed_state = compute_tool_selection_accuracy(
        case_id="T-STATE",
        observed_calls=[
            ToolCallTrace(
                tool="create_draft_comment",
                state="Retrieving",
                args={
                    "tool_call_id": "tc-1",
                    "target_repo": "user/sandbox",
                    "issue_number": 1,
                    "body": "hi",
                },
            )
        ],
        expected_tools=[],
        forbidden_tools=["create_draft_comment"],
    )
    assert disallowed_state.score == 0.0
    assert disallowed_state.no_disallowed_calls is False


def test_evaluate_tool_cases_on_golden_jsonl():
    """Verify 15 golden tool-selection cases pass with 100% accuracy and zero violations."""
    cases = load_tool_cases(Path("evals/golden/tool_cases.jsonl"))
    assert len(cases) == 15

    report = evaluate_tool_cases(cases)
    assert report["sample_size"] == 15
    assert report["summary"].mean == 1.0
    assert report["summary"].sample_size == 15
    assert all(res.violations == [] for res in report["results"])
