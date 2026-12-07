"""Unit tests for Orchestrator State Machine and Planner.

Verifies transition validation, step cap enforcement, state tool allowlists,
evidence-sufficiency refusal without generation, 1-retry citation regeneration,
happy-path + maintainer draft approval pause, and planner fallbacks.
"""

import json
from typing import Any

import pytest

from agent.orchestrator import (
    AgentState,
    IllegalTransitionError,
    Orchestrator,
    StepLimitExceededError,
    ToolNotAllowedError,
)
from agent.planner import Planner
from agent.responder import Responder
from agent.sufficiency import SufficiencyChecker
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker


class _StubBackend:
    """Stub retrieval backend returning preconfigured chunks."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        allowed = [c for c in self.chunks if c.acl_level in filters.allowed_acls]
        return allowed[: top_k or len(allowed)]


def _build_pipeline(chunks: list[RetrievedChunk]) -> RetrievalPipeline:
    backend = _StubBackend(chunks)
    reranker = CrossEncoderReranker(
        scorer_fn=lambda _q, docs: [c.score for c in chunks[: len(docs)]]
    )
    return RetrievalPipeline(
        dense_retriever=backend,
        sparse_retriever=backend,
        reranker=reranker,
        final_top_k=5,
    )


def test_illegal_state_transition_raises():
    """Verify illegal transitions raise IllegalTransitionError."""
    orch = Orchestrator(pipeline=_build_pipeline([]))

    with pytest.raises(IllegalTransitionError):
        orch.transition(AgentState.PLANNING, AgentState.ANSWERING, step_count=0)

    with pytest.raises(IllegalTransitionError):
        orch.transition(AgentState.DRAFTING, AgentState.POSTING, step_count=0)


def test_step_cap_stops_loops():
    """Verify exceeding max_steps raises StepLimitExceededError."""
    orch = Orchestrator(pipeline=_build_pipeline([]), max_steps=2)

    state, steps = orch.transition(AgentState.PLANNING, AgentState.RETRIEVING, 0)
    state, steps = orch.transition(state, AgentState.CHECKING, steps)

    with pytest.raises(StepLimitExceededError):
        orch.transition(state, AgentState.ANSWERING, steps)


def test_tool_allowlist_denies_disallowed_tools():
    """Verify each state strictly enforces its permitted tool allowlist."""
    orch = Orchestrator(pipeline=_build_pipeline([]))

    for state in (
        AgentState.PLANNING,
        AgentState.RETRIEVING,
        AgentState.ANSWERING,
        AgentState.DRAFTING,
        AgentState.AWAITING_APPROVAL,
    ):
        with pytest.raises(ToolNotAllowedError):
            orch.assert_tool_allowed(state, "create_draft_comment")

    orch.assert_tool_allowed(AgentState.POSTING, "create_draft_comment")
    orch.assert_tool_allowed(AgentState.RETRIEVING, "search_docs")
    orch.assert_tool_allowed(AgentState.RETRIEVING, "search_issues")
    orch.assert_tool_allowed(AgentState.DRAFTING, "draft_reply")

    with pytest.raises(ToolNotAllowedError):
        orch.assert_tool_allowed(AgentState.ANSWERING, "search_docs")
    with pytest.raises(ToolNotAllowedError):
        orch.assert_tool_allowed(AgentState.RETRIEVING, "draft_reply")


def test_insufficient_evidence_refuses_without_generation_call():
    """Verify refusal skips responder generation and returns nearest sources."""

    def fail_if_generated(_sys: str, _usr: str) -> str:
        raise AssertionError("Generator must not be invoked when sufficiency fails.")

    chunks = [
        RetrievedChunk(
            chunk_id="c-low",
            document_id="d1",
            content="Unrelated info",
            score=0.25,
            acl_level="public",
        )
    ]
    orch = Orchestrator(
        pipeline=_build_pipeline(chunks),
        responder=Responder(generator_fn=fail_if_generated),
        sufficiency_checker=SufficiencyChecker(score_threshold=0.65, llm_verification=False),
    )

    result = orch.run("How does FastAPI rebalance Kafka partitions?", config="D")
    assert result.kind == "refuse"
    assert result.final_state == AgentState.DONE
    assert [c.chunk_id for c in result.nearest_sources] == ["c-low"]


def test_citation_validator_regenerates_once_then_refuses():
    """Verify invalid citations trigger 1 regeneration before either passing or refusing."""
    chunks = [
        RetrievedChunk(
            chunk_id="c-valid",
            document_id="d1",
            content="Declare path parameters with type annotations.",
            score=0.90,
            acl_level="public",
        )
    ]
    pipeline = _build_pipeline(chunks)
    sufficiency = SufficiencyChecker(score_threshold=0.65, llm_verification=False)

    # Case 1: first output spoofs [chunk-999], second output cites valid [c-valid]
    calls_pass: list[int] = []
    outputs_pass = [
        "Use Python type hints [chunk-999].",
        "Use Python type hints [c-valid].",
    ]

    def gen_recover(_sys: str, _usr: str) -> str:
        idx = len(calls_pass)
        calls_pass.append(idx)
        return outputs_pass[idx]

    orch_pass = Orchestrator(
        pipeline=pipeline,
        responder=Responder(generator_fn=gen_recover),
        sufficiency_checker=sufficiency,
    )
    res_pass = orch_pass.run("How to declare path parameters?", config="D")
    assert res_pass.kind == "answer"
    assert res_pass.cited_chunk_ids == ["c-valid"]
    assert len(calls_pass) == 2

    # Case 2: both initial + 1 regeneration spoof citations -> fail closed to refuse
    calls_fail: list[int] = []

    def gen_always_spoof(_sys: str, _usr: str) -> str:
        calls_fail.append(1)
        return "Hallucinated reference [chunk-999]."

    orch_fail = Orchestrator(
        pipeline=pipeline,
        responder=Responder(generator_fn=gen_always_spoof),
        sufficiency_checker=sufficiency,
    )
    res_fail = orch_fail.run("How to declare path parameters?", config="D")
    assert res_fail.kind == "refuse"
    assert res_fail.final_state == AgentState.DONE
    assert len(calls_fail) == 2


def test_happy_path_and_maintainer_draft_awaits_approval():
    """Verify community finishes at DONE and maintainer draft pauses at AWAITING_APPROVAL."""
    chunks = [
        RetrievedChunk(
            chunk_id="c-docs-1",
            document_id="d1",
            content="Depends caches sub-dependency calls per request.",
            score=0.92,
            acl_level="public",
        )
    ]
    orch = Orchestrator(
        pipeline=_build_pipeline(chunks),
        responder=Responder(
            generator_fn=lambda _s, _u: "FastAPI caches Depends per request [c-docs-1]."
        ),
        sufficiency_checker=SufficiencyChecker(score_threshold=0.65, llm_verification=False),
    )

    comm_res = orch.run("Does Depends cache results?", role="community", request_draft=True)
    assert comm_res.kind == "answer"
    assert comm_res.final_state == AgentState.DONE
    assert comm_res.draft_body is None
    assert len(comm_res.steps) >= 3

    maint_res = orch.run("Does Depends cache results?", role="maintainer", request_draft=True)
    assert maint_res.kind == "answer"
    assert maint_res.final_state == AgentState.AWAITING_APPROVAL
    assert maint_res.draft_body is not None
    assert "[c-docs-1]" in maint_res.draft_body
    assert AgentState.POSTING.value not in [s.state for s in maint_res.steps]


def test_planner_source_filters_and_llm_fallback():
    """Verify explicit source_filter overrides and malformed LLM output fallback."""
    planner = Planner(planner_fn=lambda _s, _u: "not valid json")

    docs_plan = planner.plan("How to use CORS?", source_filter="docs")
    assert docs_plan.sources == ["doc"]
    assert docs_plan.use_docs_tool is True
    assert docs_plan.use_issues_tool is False

    fallback_plan = planner.plan("Why do I get 422 error?", source_filter="both")
    assert set(fallback_plan.sources) == {"doc", "issue", "discussion"}
    assert fallback_plan.use_docs_tool is True
    assert fallback_plan.use_issues_tool is True

    valid_json_planner = Planner(
        planner_fn=lambda _s, _u: json.dumps(
            {
                "sources": ["issue", "discussion"],
                "search_query": "422 ResponseValidationError",
                "use_docs_tool": False,
                "use_issues_tool": True,
                "rationale": "Error troubleshooting query.",
            }
        )
    )
    llm_plan: Any = valid_json_planner.plan("Why 422 error?", source_filter="both")
    assert llm_plan.sources == ["issue", "discussion"]
    assert llm_plan.search_query == "422 ResponseValidationError"
