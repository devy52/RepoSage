"""Langfuse & Local Span Tracing Module.

Purpose:
    Captures structured per-step execution spans (plan, retrieval, sufficiency,
    generation, tool calls) in memory and forwards traces to Langfuse SDK v5 when
    configured, applying optional secret/PII redaction before recording (R13,
    ARCHITECTURE.md, GUARDRAILS.md).

Inputs:
    Trace ID, span metadata/inputs/outputs, optional Langfuse client, and optional
    redaction callback.

Outputs:
    Local TraceRecord/SpanRecord objects and Langfuse observation spans.

Architecture Fit:
    Located in `agent/tracing.py`. Consumed by `agent/orchestrator.py` and the
    `/v1/traces/{id}` API endpoint.
"""

import hashlib
import logging
import os
import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from retrieval.acl import get_allowed_acl_levels
from security.redaction import redact_payload

logger = logging.getLogger("reposage-tracing")

VALID_SPAN_TYPES: frozenset[str] = frozenset(
    {"span", "agent", "retriever", "generation", "tool", "guardrail", "evaluator"}
)
_HEX32_PATTERN = re.compile(r"^[0-9a-f]{32}$")


@dataclass
class SpanRecord:
    """Single timed execution span recorded inside a request trace."""

    span_id: str
    trace_id: str
    name: str
    as_type: str
    started_at: str
    duration_ms: float = 0.0
    input_data: dict[str, Any] = field(default_factory=dict)
    output_data: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"


@dataclass
class TraceRecord:
    """Top-level trace containing all spans for a single copilot request."""

    trace_id: str
    owner_role: str
    question: str
    started_at: str
    spans: list[SpanRecord] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class TraceRecorder:
    """Records local execution traces and forwards spans to Langfuse v5 when available."""

    def __init__(
        self,
        langfuse_client: Any | None = None,
        auto_init_langfuse: bool = True,
        redact_fn: Callable[[Any], Any] | None = None,
    ) -> None:
        """Initialize TraceRecorder with optional Langfuse client and redaction callback."""
        self.redact_fn: Callable[[Any], Any] = (
            redact_fn if redact_fn is not None else redact_payload
        )
        self._traces: dict[str, TraceRecord] = {}
        self.langfuse_client: Any = langfuse_client

        if (
            self.langfuse_client is None
            and auto_init_langfuse
            and os.getenv("LANGFUSE_PUBLIC_KEY")
            and os.getenv("LANGFUSE_SECRET_KEY")
        ):
            try:
                from langfuse import Langfuse

                self.langfuse_client = Langfuse()
            except Exception as err:
                logger.warning(
                    "Failed to initialize Langfuse client (%s); local tracing only.", err
                )
                self.langfuse_client = None

    def _sanitize(self, payload: Any) -> Any:
        """Apply redaction hook when configured."""
        if self.redact_fn is not None:
            return self.redact_fn(payload)
        return payload

    def _normalize_langfuse_trace_id(self, trace_id: str) -> str:
        """Normalize any trace ID string into a 32-char lowercase hex ID for Langfuse v5."""
        clean = trace_id.lower().strip()
        if _HEX32_PATTERN.match(clean):
            return clean
        return hashlib.sha256(trace_id.encode("utf-8")).hexdigest()[:32]

    def start_trace(
        self,
        trace_id: str,
        question: str,
        owner_role: str = "community",
        metadata: dict[str, Any] | None = None,
    ) -> TraceRecord:
        """Register a new trace record for an incoming request."""
        sanitized_question = str(self._sanitize(question))
        sanitized_meta = self._sanitize(dict(metadata or {}))
        record = TraceRecord(
            trace_id=trace_id,
            owner_role=owner_role,
            question=sanitized_question,
            started_at=datetime.now(UTC).isoformat(),
            metadata=sanitized_meta if isinstance(sanitized_meta, dict) else {},
        )
        self._traces[trace_id] = record
        return record

    @contextmanager
    def span(
        self,
        trace_id: str,
        name: str,
        as_type: str = "span",
        input_data: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[SpanRecord]:
        """Context manager capturing timing, status, and Langfuse observation lifecycle."""
        if as_type not in VALID_SPAN_TYPES:
            raise ValueError(
                f"Invalid span as_type '{as_type}'. Expected one of {sorted(VALID_SPAN_TYPES)}."
            )

        sanitized_input = self._sanitize(dict(input_data or {}))
        sanitized_meta = self._sanitize(dict(metadata or {}))

        record = SpanRecord(
            span_id=f"sp-{uuid.uuid4().hex[:12]}",
            trace_id=trace_id,
            name=name,
            as_type=as_type,
            started_at=datetime.now(UTC).isoformat(),
            input_data=sanitized_input if isinstance(sanitized_input, dict) else {},
            metadata=sanitized_meta if isinstance(sanitized_meta, dict) else {},
        )

        lf_obs: Any = None
        if self.langfuse_client is not None:
            try:
                lf_trace_id = self._normalize_langfuse_trace_id(trace_id)
                lf_obs = self.langfuse_client.start_observation(
                    trace_context={"trace_id": lf_trace_id},
                    name=name,
                    as_type=as_type,
                    input=record.input_data,
                    metadata=record.metadata,
                )
            except Exception as err:
                logger.warning("Langfuse start_observation failed for '%s': %s", name, err)
                lf_obs = None

        start_t = time.perf_counter()
        try:
            yield record
        except Exception as err:
            record.status = "error"
            record.metadata["error"] = str(err)
            raise
        finally:
            record.duration_ms = (time.perf_counter() - start_t) * 1000.0
            sanitized_output = self._sanitize(record.output_data)
            sanitized_final_meta = self._sanitize(record.metadata)
            record.output_data = sanitized_output if isinstance(sanitized_output, dict) else {}
            record.metadata = sanitized_final_meta if isinstance(sanitized_final_meta, dict) else {}

            if trace_id not in self._traces:
                self.start_trace(trace_id=trace_id, question="", owner_role="community")
            self._traces[trace_id].spans.append(record)

            if lf_obs is not None:
                try:
                    lf_obs.update(
                        output=record.output_data,
                        metadata=record.metadata,
                        level="ERROR" if record.status == "error" else "DEFAULT",
                    )
                    lf_obs.end()
                except Exception as err:
                    logger.warning("Langfuse span close failed for '%s': %s", name, err)

    def get_trace(
        self,
        trace_id: str,
        requester_role: str | None = None,
    ) -> TraceRecord | None:
        """Return the recorded TraceRecord by ID, enforcing role ACLs when specified."""
        record = self._traces.get(trace_id)
        if record is None or requester_role is None:
            return record

        owner_acls = set(get_allowed_acl_levels(record.owner_role))
        requester_acls = set(get_allowed_acl_levels(requester_role))
        if not owner_acls.issubset(requester_acls):
            raise PermissionError(f"Access denied to trace '{trace_id}'.")
        return record

    def flush(self) -> None:
        """Flush buffered observations to Langfuse if a client is configured."""
        if self.langfuse_client is not None:
            try:
                self.langfuse_client.flush()
            except Exception as err:
                logger.warning("Langfuse flush failed: %s", err)
