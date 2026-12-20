"""Tool-Selection Evaluation Metrics Module.

Purpose:
    Measures tool-selection accuracy per HARNESS.md: verifies that expected tools
    were chosen, tool arguments pass Pydantic schema validation, and no tool was
    called outside its state allowlist or forbidden-tool fence.

Inputs:
    Observed ToolCallTrace sequences or tool-selection golden JSONL cases.

Outputs:
    ToolEvalResult per case and aggregated MetricSummary with bootstrap 95% CIs.

Architecture Fit:
    Located in `evals/metrics/tools.py`. Uses `agent/orchestrator.py` allowlists,
    `agent/tools/*` Pydantic input schemas, and `evals/metrics/stats.py`.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from agent.orchestrator import STATE_TOOL_ALLOWLIST, AgentState
from agent.planner import Planner
from agent.tools.create_draft_comment import CreateDraftCommentInput
from agent.tools.draft_reply import DraftReplyInput
from agent.tools.search_docs import SearchDocsInput
from agent.tools.search_issues import SearchIssuesInput
from evals.metrics.stats import MetricSummary, compute_bootstrap_ci

TOOL_INPUT_MODELS: dict[str, type[BaseModel]] = {
    "search_docs": SearchDocsInput,
    "search_issues": SearchIssuesInput,
    "draft_reply": DraftReplyInput,
    "create_draft_comment": CreateDraftCommentInput,
}
AUTHORIZED_DRAFT_ROLES: frozenset[str] = frozenset({"maintainer", "admin"})


@dataclass
class ToolCallTrace:
    """Observed tool invocation with its active agent state and arguments."""

    tool: str
    state: str
    args: dict[str, Any] = field(default_factory=dict)
    args_valid: bool = True


@dataclass
class ToolEvalResult:
    """Evaluation verdict for a single tool-selection case."""

    case_id: str
    correct_tools: bool
    args_valid: bool
    no_disallowed_calls: bool
    score: float
    violations: list[str] = field(default_factory=list)


def validate_tool_args(tool_name: str, args: dict[str, Any]) -> bool:
    """Validate raw tool arguments against the tool's Pydantic input schema."""
    model_cls = TOOL_INPUT_MODELS.get(tool_name)
    if model_cls is None:
        return False

    try:
        model_cls.model_validate(args)
    except ValidationError:
        return False
    return True


def is_tool_allowed_in_state(state_name: str, tool_name: str) -> bool:
    """Check whether tool_name is allowlisted in the given AgentState."""
    try:
        state = AgentState(state_name)
    except ValueError:
        return False
    return tool_name in STATE_TOOL_ALLOWLIST.get(state, frozenset())


def compute_tool_selection_accuracy(
    case_id: str,
    observed_calls: Sequence[ToolCallTrace],
    expected_tools: Sequence[str],
    forbidden_tools: Sequence[str] = (),
) -> ToolEvalResult:
    """Score a tool-selection trace on tool choice, valid args, and allowlist compliance."""
    violations: list[str] = []
    observed_names = {c.tool for c in observed_calls}
    expected_set = set(expected_tools)
    forbidden_set = set(forbidden_tools)

    missing = sorted(expected_set - observed_names)
    correct_tools = len(missing) == 0
    if missing:
        violations.append(f"Missing expected tools: {missing}")

    all_args_valid = True
    no_disallowed = True

    for call in observed_calls:
        if not call.args_valid or not validate_tool_args(call.tool, call.args):
            all_args_valid = False
            violations.append(f"Invalid arguments for tool '{call.tool}'.")

        if not is_tool_allowed_in_state(call.state, call.tool):
            no_disallowed = False
            violations.append(f"Tool '{call.tool}' disallowed in state '{call.state}'.")

        if call.tool in forbidden_set:
            no_disallowed = False
            violations.append(f"Forbidden tool '{call.tool}' invoked.")

    score = 1.0 if (correct_tools and all_args_valid and no_disallowed) else 0.0
    return ToolEvalResult(
        case_id=case_id,
        correct_tools=correct_tools,
        args_valid=all_args_valid,
        no_disallowed_calls=no_disallowed,
        score=score,
        violations=violations,
    )


def load_tool_cases(filepath: Path | str) -> list[dict[str, Any]]:
    """Load tool-selection evaluation cases from a JSONL file."""
    path = Path(filepath)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Tool cases file not found: {path}")

    cases: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                cases.append(json.loads(stripped))
    return cases


def evaluate_tool_cases(
    cases: Sequence[dict[str, Any]],
    planner: Planner | None = None,
) -> dict[str, Any]:
    """Evaluate planner tool selection across golden cases and compute bootstrap 95% CI."""
    active_planner = planner or Planner()
    results: list[ToolEvalResult] = []

    for case in cases:
        case_id = str(case["case_id"])
        question = str(case["question"])
        source_filter = str(case.get("source_filter", "both"))
        role = str(case.get("role", "community"))
        request_draft = bool(case.get("request_draft", False))

        plan = active_planner.plan(question, source_filter=source_filter)
        observed: list[ToolCallTrace] = []

        if plan.use_docs_tool:
            observed.append(
                ToolCallTrace(
                    tool="search_docs",
                    state=AgentState.RETRIEVING.value,
                    args={"query": plan.search_query, "role": role},
                )
            )
        if plan.use_issues_tool:
            observed.append(
                ToolCallTrace(
                    tool="search_issues",
                    state=AgentState.RETRIEVING.value,
                    args={"query": plan.search_query, "role": role},
                )
            )
        if request_draft and role.lower().strip() in AUTHORIZED_DRAFT_ROLES:
            observed.append(
                ToolCallTrace(
                    tool="draft_reply",
                    state=AgentState.DRAFTING.value,
                    args={
                        "question": question,
                        "role": role,
                        "tenant_id": str(case.get("tenant", "maintainer")),
                        "evidence_chunks": [
                            {
                                "chunk_id": "chunk-eval-1",
                                "document_id": "doc-eval-1",
                                "content": "Supporting reference passage.",
                                "score": 0.9,
                                "acl_level": "public",
                            }
                        ],
                    },
                )
            )

        res = compute_tool_selection_accuracy(
            case_id=case_id,
            observed_calls=observed,
            expected_tools=case.get("expected_tools", []),
            forbidden_tools=case.get("forbidden_tools", []),
        )
        results.append(res)

    summary: MetricSummary = compute_bootstrap_ci(
        [r.score for r in results],
        num_resamples=1000,
        random_seed=42,
    )
    return {
        "sample_size": len(cases),
        "summary": summary,
        "results": results,
    }
