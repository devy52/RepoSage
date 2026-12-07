"""Unit tests for Langfuse & Local Span Tracing (agent/tracing.py).

Verifies local span recording, duration tracking, error status propagation,
Langfuse v5 observation lifecycle, redaction hooks, and Orchestrator span wiring.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest

from agent.orchestrator import Orchestrator
from agent.responder import Responder
from agent.sufficiency import SufficiencyChecker
from agent.tracing import TraceRecorder
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker


def test_trace_recorder_captures_spans_and_durations_locally():
    """Verify start_trace and spans capture timing and output dicts locally."""
    tracer = TraceRecorder(auto_init_langfuse=False)
    tracer.start_trace("tr-local-1", question="How to use Depends?", owner_role="community")

    for name, kind in (("plan", "agent"), ("retrieve", "retriever"), ("answer", "generation")):
        with tracer.span("tr-local-1", name=name, as_type=kind, input_data={"step": name}) as sp:
            sp.output_data = {"done": True}

    trace = tracer.get_trace("tr-local-1")
    assert trace is not None
    assert trace.owner_role == "community"
    assert [s.name for s in trace.spans] == ["plan", "retrieve", "answer"]
    for span in trace.spans:
        assert span.status == "ok"
        assert span.duration_ms >= 0.0
        assert span.output_data == {"done": True}


def test_trace_recorder_records_error_status_without_swallowing_exception():
    """Verify span records error status and metadata while re-raising exceptions."""
    tracer = TraceRecorder(auto_init_langfuse=False)
    tracer.start_trace("tr-err-1", question="Will fail?")

    with pytest.raises(RuntimeError, match="boom"), tracer.span("tr-err-1", name="retrieve"):
        raise RuntimeError("boom")

    trace = tracer.get_trace("tr-err-1")
    assert trace is not None
    assert len(trace.spans) == 1
    assert trace.spans[0].status == "error"
    assert "boom" in trace.spans[0].metadata["error"]


def test_trace_recorder_forwards_to_langfuse_v5_client():
    """Verify Langfuse v5 start_observation, update, end, and flush calls."""
    mock_obs = MagicMock()
    mock_client = MagicMock()
    mock_client.start_observation.return_value = mock_obs

    tracer = TraceRecorder(langfuse_client=mock_client, auto_init_langfuse=False)
    tracer.start_trace("tr-lf-1", question="Question")

    with tracer.span("tr-lf-1", name="retrieve", as_type="retriever", input_data={"q": "x"}) as sp:
        sp.output_data = {"count": 2}

    tracer.flush()

    mock_client.start_observation.assert_called_once()
    call_kwargs = mock_client.start_observation.call_args.kwargs
    assert len(call_kwargs["trace_context"]["trace_id"]) == 32
    assert call_kwargs["name"] == "retrieve"
    assert call_kwargs["as_type"] == "retriever"
    assert call_kwargs["input"] == {"q": "x"}
    mock_obs.update.assert_called_once()
    mock_obs.end.assert_called_once()
    mock_client.flush.assert_called_once()


def test_trace_recorder_applies_redaction_hook():
    """Verify redact_fn scrubs sensitive strings from trace and span payloads."""

    def scrub(obj: Any) -> Any:
        if isinstance(obj, str):
            return obj.replace("sk-secret", "[REDACTED]")
        if isinstance(obj, dict):
            return {k: scrub(v) for k, v in obj.items()}
        return obj

    tracer = TraceRecorder(auto_init_langfuse=False, redact_fn=scrub)
    tracer.start_trace("tr-red-1", question="My key is sk-secret")

    with tracer.span("tr-red-1", name="plan", input_data={"token": "sk-secret"}) as sp:
        sp.output_data = {"echo": "sk-secret"}

    trace = tracer.get_trace("tr-red-1")
    assert trace is not None
    assert "sk-secret" not in trace.question
    assert trace.spans[0].input_data["token"] == "[REDACTED]"
    assert trace.spans[0].output_data["echo"] == "[REDACTED]"


def test_trace_recorder_applies_default_secret_and_pii_redaction():
    """Verify default TraceRecorder automatically scrubs emails, tokens, and headers."""
    tracer = TraceRecorder(auto_init_langfuse=False)
    tracer.start_trace(
        "tr-default-red-1",
        question="Send to bob@example.org with ghp_1234567890abcdef",
        metadata={"Authorization": "Bearer secret-jwt-token-value"},
    )

    with (
        pytest.raises(RuntimeError),
        tracer.span(
            "tr-default-red-1",
            name="tool_call",
            as_type="tool",
            input_data={"api_key": "sk-proj-1234567890abcdef"},
        ) as sp,
    ):
        sp.output_data = {"note": "contact security@fastapi.org"}
        raise RuntimeError("failed with nvapi-1234567890abcdef")

    trace = tracer.get_trace("tr-default-red-1")
    assert trace is not None
    assert "bob@example.org" not in trace.question
    assert "ghp_1234567890abcdef" not in trace.question
    assert trace.metadata["Authorization"] == "[REDACTED_HEADER]"

    span = trace.spans[0]
    assert span.input_data["api_key"] == "[REDACTED_SECRET]"
    assert "security@fastapi.org" not in span.output_data["note"]
    assert "nvapi-1234567890abcdef" not in span.metadata["error"]


class _StubBackend:
    """Stub retrieval backend returning preset chunks."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        return self.chunks[: top_k or len(self.chunks)]


def test_orchestrator_records_spans_for_full_run():
    """Verify Orchestrator records all 5 spans during a maintainer draft run."""
    chunk = RetrievedChunk(
        chunk_id="chunk-1",
        document_id="doc-1",
        content="FastAPI validates responses via response_model.",
        score=0.9,
        acl_level="public",
    )
    backend = _StubBackend([chunk])
    pipeline = RetrievalPipeline(
        dense_retriever=backend,
        sparse_retriever=backend,
        reranker=CrossEncoderReranker(scorer_fn=lambda _q, docs: [0.9 for _ in docs]),
    )
    tracer = TraceRecorder(auto_init_langfuse=False)

    orch = Orchestrator(
        pipeline=pipeline,
        responder=Responder(generator_fn=lambda _s, _u: "Use response_model [chunk-1]."),
        sufficiency_checker=SufficiencyChecker(score_threshold=0.65, llm_verification=False),
        tracer=tracer,
    )

    res = orch.run("How does response_model work?", role="maintainer", request_draft=True)
    trace = tracer.get_trace(res.trace_id)
    assert trace is not None
    assert [s.name for s in trace.spans] == [
        "plan",
        "retrieve",
        "sufficiency_check",
        "answer",
        "draft_reply",
    ]
