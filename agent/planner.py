"""Query and Source Planner Module.

Purpose:
    Determines which corpus sources (`doc`, `issue`, `discussion`) and search query
    to dispatch for a user question using deterministic rules with optional LLM
    query planning validated by Pydantic.

Inputs:
    User question string and explicit source_filter (`both`, `docs`, `issues`).

Outputs:
    Validated PlanOutput instance specifying sources, query string, and tool flags.

Architecture Fit:
    Located in `agent/planner.py`. Invoked during the `Planning` state in
    `agent/orchestrator.py` (TRD.md, ADR-004).
"""

import json
import logging
import re
from collections.abc import Callable

from pydantic import BaseModel, Field, ValidationError, field_validator

from router.router import ModelRouter, RouterExhausted

logger = logging.getLogger("reposage-planner")

VALID_SOURCE_TYPES: frozenset[str] = frozenset(
    {"doc", "issue", "discussion", "code_doc", "triage_note"}
)
SOURCE_MAP: dict[str, list[str]] = {
    "docs": ["doc"],
    "issues": ["issue", "discussion"],
    "both": ["doc", "issue", "discussion"],
}
ISSUE_HINT_KEYWORDS: tuple[str, ...] = (
    "error",
    "422",
    "500",
    "bug",
    "crash",
    "issue",
    "fails",
    "failing",
    "exception",
    "traceback",
)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class PlanOutput(BaseModel):
    """Typed output produced by the planner for the retrieval stage."""

    sources: list[str] = Field(..., min_length=1)
    search_query: str = Field(..., min_length=1)
    use_docs_tool: bool = True
    use_issues_tool: bool = True
    rationale: str = ""

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, value: list[str]) -> list[str]:
        """Ensure all requested source types belong to the ontology enum."""
        normalized = [v.strip().lower() for v in value if v.strip()]
        if not normalized or any(s not in VALID_SOURCE_TYPES for s in normalized):
            raise ValueError(f"Invalid source type in {value}")
        return list(dict.fromkeys(normalized))


class Planner:
    """Selects retrieval sources and normalized query for the orchestrator."""

    def __init__(
        self,
        router: ModelRouter | None = None,
        planner_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        """Initialize the Planner with optional ModelRouter or callable override."""
        self.router = router
        self.planner_fn = planner_fn

    def _heuristic_plan(self, question: str, source_filter: str) -> PlanOutput:
        """Build a deterministic plan from explicit source filters and query hints."""
        clean_filter = source_filter.lower().strip()
        sources = list(SOURCE_MAP.get(clean_filter, SOURCE_MAP["both"]))
        use_docs = "doc" in sources
        use_issues = any(s in sources for s in ("issue", "discussion"))

        q_lower = question.lower()
        has_issue_hint = any(kw in q_lower for kw in ISSUE_HINT_KEYWORDS)
        rationale = (
            "Issue-hint keywords detected; prioritizing issues/discussions alongside docs."
            if has_issue_hint and clean_filter == "both"
            else f"Deterministic plan for source_filter='{clean_filter}'."
        )

        return PlanOutput(
            sources=sources,
            search_query=question.strip(),
            use_docs_tool=use_docs,
            use_issues_tool=use_issues,
            rationale=rationale,
        )

    def plan(self, question: str, source_filter: str = "both") -> PlanOutput:
        """Plan retrieval sources and query, falling back cleanly on LLM failures."""
        heuristic = self._heuristic_plan(question, source_filter)
        clean_filter = source_filter.lower().strip()

        if clean_filter in ("docs", "issues") or (self.planner_fn is None and self.router is None):
            return heuristic

        sys_prompt = (
            "You are the RepoSage query planner. Choose sources from "
            "['doc', 'issue', 'discussion'] and return JSON matching: "
            '{"sources": [...], "search_query": "...", '
            '"use_docs_tool": true, "use_issues_tool": true, "rationale": "..."}'
        )
        user_prompt = f"Question: {question.strip()}"

        try:
            if self.planner_fn is not None:
                raw_text = self.planner_fn(sys_prompt, user_prompt)
            else:
                assert self.router is not None
                messages = [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ]
                raw_text = self.router.call("planner", messages).text

            cleaned = _CODE_FENCE_RE.sub("", raw_text.strip()).strip()
            parsed = json.loads(cleaned)
            return PlanOutput.model_validate(parsed)
        except (RouterExhausted, json.JSONDecodeError, ValidationError, TypeError) as err:
            logger.warning("Planner LLM output unusable (%s); using heuristic plan.", err)
            return heuristic
