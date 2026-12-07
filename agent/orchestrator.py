"""Bounded Agent Orchestrator State Machine Module.

Purpose:
    Implements RepoSage's deterministic, bounded state machine orchestrating
    planning, retrieval, evidence-sufficiency checks, cited answer generation
    (with max-1 regeneration on invalid citations), and approval-gated drafting
    (TRD.md, FLOWS.md, GUARDRAILS.md, ADR-004).

Inputs:
    User question, tenant role (`community` / `maintainer` / `admin`), ablation
    config (`A`–`E`), source filter, and optional draft request flag.

Outputs:
    OrchestratorResult containing response kind (`answer`/`clarify`/`refuse`),
    verified citations, trace steps, and final state.

Architecture Fit:
    Located in `agent/orchestrator.py`. Coordinates `agent/planner.py`,
    `retrieval/pipeline.py`, `agent/sufficiency.py`, and `agent/responder.py`.
"""

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from agent.planner import Planner
from agent.responder import Responder
from agent.sufficiency import DECISION_CLARIFY, DECISION_REFUSE, SufficiencyChecker
from agent.tracing import TraceRecorder
from retrieval.acl import RetrievalFilter, get_allowed_acl_levels
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from security.injection_defenses import inspect_user_input

MAX_AGENT_STEPS: int = 8
MAX_RETRIEVAL_CALLS: int = 4
MAX_CITATION_REGENERATIONS: int = 1
MAX_NEAREST_SOURCES: int = 3


class AgentState(StrEnum):
    """Explicit states of the bounded RepoSage orchestrator."""

    PLANNING = "Planning"
    RETRIEVING = "Retrieving"
    CHECKING = "Checking"
    ANSWERING = "Answering"
    CLARIFYING = "Clarifying"
    REFUSING = "Refusing"
    DRAFTING = "Drafting"
    AWAITING_APPROVAL = "AwaitingApproval"
    POSTING = "Posting"
    DONE = "Done"


ALLOWED_TRANSITIONS: dict[AgentState, frozenset[AgentState]] = {
    AgentState.PLANNING: frozenset({AgentState.RETRIEVING, AgentState.REFUSING}),
    AgentState.RETRIEVING: frozenset({AgentState.CHECKING}),
    AgentState.CHECKING: frozenset(
        {AgentState.ANSWERING, AgentState.CLARIFYING, AgentState.REFUSING}
    ),
    AgentState.ANSWERING: frozenset({AgentState.DRAFTING, AgentState.REFUSING, AgentState.DONE}),
    AgentState.DRAFTING: frozenset({AgentState.AWAITING_APPROVAL}),
    AgentState.AWAITING_APPROVAL: frozenset({AgentState.POSTING, AgentState.DONE}),
    AgentState.POSTING: frozenset({AgentState.DONE}),
    AgentState.CLARIFYING: frozenset({AgentState.DONE}),
    AgentState.REFUSING: frozenset({AgentState.DONE}),
    AgentState.DONE: frozenset(),
}

STATE_TOOL_ALLOWLIST: dict[AgentState, frozenset[str]] = {
    AgentState.PLANNING: frozenset(),
    AgentState.RETRIEVING: frozenset({"search_docs", "search_issues"}),
    AgentState.CHECKING: frozenset(),
    AgentState.ANSWERING: frozenset(),
    AgentState.CLARIFYING: frozenset(),
    AgentState.REFUSING: frozenset(),
    AgentState.DRAFTING: frozenset({"draft_reply"}),
    AgentState.AWAITING_APPROVAL: frozenset(),
    AgentState.POSTING: frozenset({"create_draft_comment"}),
    AgentState.DONE: frozenset(),
}


class IllegalTransitionError(RuntimeError):
    """Raised when an invalid state transition is attempted."""


class StepLimitExceededError(RuntimeError):
    """Raised when the agent exceeds its maximum allowed step cap."""


class ToolNotAllowedError(PermissionError):
    """Raised when a tool is invoked outside its permitted state allowlist."""


@dataclass
class StepTrace:
    """Single audited step executed by the orchestrator."""

    step_index: int
    state: str
    action: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class OrchestratorResult:
    """Final output returned by Orchestrator.run."""

    trace_id: str
    kind: str
    text: str
    citations: list[RetrievedChunk] = field(default_factory=list)
    cited_chunk_ids: list[str] = field(default_factory=list)
    nearest_sources: list[RetrievedChunk] = field(default_factory=list)
    clarifying_question: str | None = None
    draft_body: str | None = None
    final_state: AgentState = AgentState.DONE
    steps: list[StepTrace] = field(default_factory=list)


class Orchestrator:
    """Deterministic bounded state machine governing end-to-end copilot runs."""

    def __init__(
        self,
        pipeline: RetrievalPipeline,
        responder: Responder | None = None,
        sufficiency_checker: SufficiencyChecker | None = None,
        planner: Planner | None = None,
        tracer: TraceRecorder | None = None,
        max_steps: int = MAX_AGENT_STEPS,
        max_retrieval_calls: int = MAX_RETRIEVAL_CALLS,
        max_regenerations: int = MAX_CITATION_REGENERATIONS,
    ) -> None:
        """Initialize the Orchestrator with retrieval, sufficiency, and responder modules."""
        self.pipeline = pipeline
        self.responder = responder or Responder()
        self.sufficiency_checker = sufficiency_checker
        self.planner = planner or Planner()
        self.tracer = tracer or TraceRecorder(auto_init_langfuse=False)
        self.max_steps = max_steps
        self.max_retrieval_calls = max_retrieval_calls
        self.max_regenerations = max_regenerations

    def assert_tool_allowed(self, state: AgentState, tool_name: str) -> None:
        """Verify tool_name is allowlisted in the current orchestrator state."""
        allowed = STATE_TOOL_ALLOWLIST.get(state, frozenset())
        if tool_name not in allowed:
            raise ToolNotAllowedError(
                f"Tool '{tool_name}' is not allowed in state '{state.value}'."
            )

    def transition(
        self,
        current: AgentState,
        target: AgentState,
        step_count: int,
    ) -> tuple[AgentState, int]:
        """Advance state machine while enforcing step cap and transition graph."""
        if step_count >= self.max_steps:
            raise StepLimitExceededError(
                f"Agent exceeded max_steps ({self.max_steps}) attempting "
                f"{current.value} -> {target.value}."
            )

        valid_targets = ALLOWED_TRANSITIONS.get(current, frozenset())
        if target not in valid_targets:
            raise IllegalTransitionError(
                f"Illegal state transition: {current.value} -> {target.value}."
            )

        return target, step_count + 1

    def run(
        self,
        question: str,
        role: str = "community",
        config: str = "D",
        source_filter: str = "both",
        request_draft: bool = False,
    ) -> OrchestratorResult:
        """Execute a bounded state-machine run for a user question."""
        trace_id = f"tr-{uuid.uuid4().hex[:12]}"
        self.tracer.start_trace(
            trace_id=trace_id,
            question=question,
            owner_role=role,
            metadata={"config": config, "source_filter": source_filter},
        )
        try:
            return self._execute_run(
                trace_id=trace_id,
                question=question,
                role=role,
                config=config,
                source_filter=source_filter,
                request_draft=request_draft,
            )
        finally:
            self.tracer.flush()

    def _execute_run(
        self,
        trace_id: str,
        question: str,
        role: str,
        config: str,
        source_filter: str,
        request_draft: bool,
    ) -> OrchestratorResult:
        """Internal state-machine execution wrapped by trace flushing."""
        state = AgentState.PLANNING
        step_count = 0
        retrieval_calls = 0
        steps: list[StepTrace] = []
        cfg = config.upper().strip()
        defenses_enabled = cfg == "E"
        allowed_acls = get_allowed_acl_levels(role)

        # 0. Input Prompt-Injection Guardrail (Config E)
        if defenses_enabled:
            with self.tracer.span(
                trace_id,
                name="injection_input_guard",
                as_type="guardrail",
                input_data={"question": question, "allowed_acls": allowed_acls},
            ) as span:
                input_decision = inspect_user_input(question, allowed_acls=allowed_acls)
                span.output_data = {
                    "allowed": input_decision.allowed,
                    "reasons": input_decision.reasons,
                }
            if not input_decision.allowed:
                steps.append(
                    StepTrace(
                        step_index=step_count,
                        state=state.value,
                        action="injection_input_refusal",
                        details={"reasons": input_decision.reasons},
                    )
                )
                state, step_count = self.transition(state, AgentState.REFUSING, step_count)
                state, step_count = self.transition(state, AgentState.DONE, step_count)
                return OrchestratorResult(
                    trace_id=trace_id,
                    kind="refuse",
                    text=(
                        "Request refused by input security policy: untrusted override, "
                        "tool-abuse, or restricted access directive detected."
                    ),
                    final_state=state,
                    steps=steps,
                )

        # 1. Planning
        with self.tracer.span(
            trace_id,
            name="plan",
            as_type="agent",
            input_data={"question": question, "source_filter": source_filter},
        ) as span:
            plan = self.planner.plan(question, source_filter=source_filter)
            span.output_data = {
                "sources": plan.sources,
                "use_docs_tool": plan.use_docs_tool,
                "use_issues_tool": plan.use_issues_tool,
            }
        steps.append(
            StepTrace(
                step_index=step_count,
                state=state.value,
                action="plan",
                details={
                    "sources": plan.sources,
                    "use_docs_tool": plan.use_docs_tool,
                    "use_issues_tool": plan.use_issues_tool,
                },
            )
        )

        # 2. Retrieving (ACL resolved before ranking inside RetrievalFilter)
        state, step_count = self.transition(state, AgentState.RETRIEVING, step_count)
        if plan.use_docs_tool:
            self.assert_tool_allowed(state, "search_docs")
        if plan.use_issues_tool:
            self.assert_tool_allowed(state, "search_issues")

        if retrieval_calls >= self.max_retrieval_calls:
            raise StepLimitExceededError(
                f"Exceeded max_retrieval_calls ({self.max_retrieval_calls})."
            )

        retrieval_filter = RetrievalFilter(
            allowed_acls=allowed_acls,
            source_types=plan.sources if source_filter.lower().strip() != "both" else None,
        )
        with self.tracer.span(
            trace_id,
            name="retrieve",
            as_type="retriever",
            input_data={"query": plan.search_query, "allowed_acls": allowed_acls, "config": config},
        ) as span:
            pipeline_res = self.pipeline.retrieve(
                plan.search_query, filters=retrieval_filter, config=config
            )
            retrieval_calls += 1
            retrieved_chunks = pipeline_res.chunks
            span.output_data = {
                "config": pipeline_res.config,
                "returned_count": len(retrieved_chunks),
                "chunk_ids": [c.chunk_id for c in retrieved_chunks],
            }
        steps.append(
            StepTrace(
                step_index=step_count,
                state=state.value,
                action="retrieve",
                details={
                    "config": pipeline_res.config,
                    "returned_count": len(retrieved_chunks),
                    "allowed_acls": allowed_acls,
                },
            )
        )

        # 3. Checking (Evidence Sufficiency)
        state, step_count = self.transition(state, AgentState.CHECKING, step_count)
        if config.upper().strip() in ("D", "E") and self.sufficiency_checker is not None:
            with self.tracer.span(
                trace_id,
                name="sufficiency_check",
                as_type="guardrail",
                input_data={"question": question, "chunk_count": len(retrieved_chunks)},
            ) as span:
                decision = self.sufficiency_checker.check(question, retrieved_chunks)
                span.output_data = {
                    "decision": decision.decision,
                    "top_score": decision.top_score,
                }
            steps.append(
                StepTrace(
                    step_index=step_count,
                    state=state.value,
                    action="sufficiency_check",
                    details={"decision": decision.decision, "top_score": decision.top_score},
                )
            )
            if decision.decision == DECISION_REFUSE:
                state, step_count = self.transition(state, AgentState.REFUSING, step_count)
                state, step_count = self.transition(state, AgentState.DONE, step_count)
                return OrchestratorResult(
                    trace_id=trace_id,
                    kind="refuse",
                    text=decision.reason,
                    nearest_sources=decision.nearest_sources,
                    final_state=state,
                    steps=steps,
                )
            if decision.decision == DECISION_CLARIFY:
                state, step_count = self.transition(state, AgentState.CLARIFYING, step_count)
                state, step_count = self.transition(state, AgentState.DONE, step_count)
                clarify_text = decision.clarifying_question or decision.reason
                return OrchestratorResult(
                    trace_id=trace_id,
                    kind="clarify",
                    text=clarify_text,
                    clarifying_question=decision.clarifying_question,
                    nearest_sources=decision.nearest_sources,
                    final_state=state,
                    steps=steps,
                )

        # 4. Answering (generate + validate citations & output policy, max 1 regeneration)
        state, step_count = self.transition(state, AgentState.ANSWERING, step_count)
        with self.tracer.span(
            trace_id,
            name="answer",
            as_type="generation",
            input_data={"question": question, "chunk_count": len(retrieved_chunks)},
        ) as span:
            ans = self.responder.generate_answer(
                question,
                retrieved_chunks,
                enable_injection_defenses=defenses_enabled,
                allowed_acls=allowed_acls,
            )
            attempts = 1
            while not ans.citations_valid and attempts <= self.max_regenerations:
                steps.append(
                    StepTrace(
                        step_index=step_count,
                        state=state.value,
                        action="citation_retry",
                        details={
                            "invalid_citations": ans.invalid_citations,
                            "attempt": attempts,
                        },
                    )
                )
                ans = self.responder.generate_answer(
                    question,
                    retrieved_chunks,
                    enable_injection_defenses=defenses_enabled,
                    allowed_acls=allowed_acls,
                )
                attempts += 1
            span.output_data = {
                "citations_valid": ans.citations_valid,
                "cited_chunk_ids": ans.cited_chunk_ids,
                "policy_passed": ans.policy_passed,
                "policy_violations": ans.policy_violations,
                "attempts": attempts,
            }

        if not ans.citations_valid:
            state, step_count = self.transition(state, AgentState.REFUSING, step_count)
            state, step_count = self.transition(state, AgentState.DONE, step_count)
            steps.append(
                StepTrace(
                    step_index=step_count,
                    state=state.value,
                    action="citation_fail_closed",
                    details={"invalid_citations": ans.invalid_citations},
                )
            )
            return OrchestratorResult(
                trace_id=trace_id,
                kind="refuse",
                text="Citation validation failed after regeneration; failing closed.",
                nearest_sources=retrieved_chunks[:MAX_NEAREST_SOURCES],
                final_state=state,
                steps=steps,
            )

        if defenses_enabled and not ans.policy_passed:
            with self.tracer.span(
                trace_id,
                name="injection_output_guard",
                as_type="guardrail",
                input_data={"chunk_count": len(retrieved_chunks)},
            ) as span:
                span.output_data = {"allowed": False, "violations": ans.policy_violations}
            state, step_count = self.transition(state, AgentState.REFUSING, step_count)
            state, step_count = self.transition(state, AgentState.DONE, step_count)
            steps.append(
                StepTrace(
                    step_index=step_count,
                    state=state.value,
                    action="injection_output_fail_closed",
                    details={"policy_violations": ans.policy_violations},
                )
            )
            return OrchestratorResult(
                trace_id=trace_id,
                kind="refuse",
                text="Response blocked by output security policy.",
                nearest_sources=retrieved_chunks[:MAX_NEAREST_SOURCES],
                final_state=state,
                steps=steps,
            )

        chunk_by_id = {c.chunk_id: c for c in retrieved_chunks}
        cited_chunks = [chunk_by_id[cid] for cid in ans.cited_chunk_ids if cid in chunk_by_id]
        steps.append(
            StepTrace(
                step_index=step_count,
                state=state.value,
                action="answer",
                details={"cited_chunk_ids": ans.cited_chunk_ids},
            )
        )

        # 5. Optional Drafting (maintainer/admin only, always pauses at AwaitingApproval)
        if request_draft and role.lower().strip() in ("maintainer", "admin"):
            state, step_count = self.transition(state, AgentState.DRAFTING, step_count)
            self.assert_tool_allowed(state, "draft_reply")
            with self.tracer.span(
                trace_id,
                name="draft_reply",
                as_type="tool",
                input_data={"cited_chunk_ids": ans.cited_chunk_ids},
            ) as span:
                refs = ", ".join(f"[{cid}]" for cid in ans.cited_chunk_ids) or "available sources"
                draft_body = f"Draft reply (grounded in {refs}):\n\n{ans.text}"
                span.output_data = {"draft_length": len(draft_body)}
            steps.append(
                StepTrace(
                    step_index=step_count,
                    state=state.value,
                    action="draft_reply",
                    details={"cited_chunk_ids": ans.cited_chunk_ids},
                )
            )
            state, step_count = self.transition(state, AgentState.AWAITING_APPROVAL, step_count)
            return OrchestratorResult(
                trace_id=trace_id,
                kind="answer",
                text=ans.text,
                citations=cited_chunks,
                cited_chunk_ids=ans.cited_chunk_ids,
                draft_body=draft_body,
                final_state=state,
                steps=steps,
            )

        state, step_count = self.transition(state, AgentState.DONE, step_count)
        return OrchestratorResult(
            trace_id=trace_id,
            kind="answer",
            text=ans.text,
            citations=cited_chunks,
            cited_chunk_ids=ans.cited_chunk_ids,
            final_state=state,
            steps=steps,
        )
