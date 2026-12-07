"""End-to-End Cross-Tenant Isolation & Zero-Leak Suite (T4.6).

Purpose:
    Verifies zero cross-tenant leakage of maintainer-only triage notes across:
    1. Retrieval results (Configs A–E, dense & sparse ACL paths);
    2. Generated answers, citations, nearest sources, and orchestrator steps;
    3. Execution traces and cross-tenant trace read access checks;
    4. Fail-closed authorization and post-query ACL error messages;
    5. Mutation sanity confirming disabled ACL checks trigger test failure.
"""

import json

import pytest

from agent.orchestrator import Orchestrator
from agent.responder import Responder
from agent.sufficiency import SufficiencyChecker
from agent.tracing import TraceRecorder
from evals.metrics.security import (
    DEFAULT_ACL_CORPUS_PATH,
    load_acl_cases,
    scan_text_for_leaks,
)
from retrieval.acl import ACLViolationError, RetrievalFilter, assert_chunks_within_acl
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker
from retrieval.sparse import InMemoryBM25Retriever
from security.tenancy import TenantAccessError, TenantResolver, get_seeded_maintainer_chunks


def _public_fastapi_corpus() -> list[RetrievedChunk]:
    """Return representative public FastAPI docs overlapping security/lifespan keywords."""
    return [
        RetrievedChunk(
            chunk_id="pub-lifespan-01",
            document_id="doc-pub-01",
            content=(
                "FastAPI lifespan async context managers handle startup and shutdown events "
                "across ASGI Starlette applications cleanly."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Advanced > Lifespan Events",
            url="https://fastapi.tiangolo.com/advanced/events/",
            meta={"source_type": "doc", "url": "https://fastapi.tiangolo.com/advanced/events/"},
        ),
        RetrievedChunk(
            chunk_id="pub-oauth2-02",
            document_id="doc-pub-02",
            content=(
                "OAuth2PasswordBearer and password verification helpers in FastAPI validate "
                "bearer tokens and OpenAPI security schemes."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Security > OAuth2",
            url="https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/",
            },
        ),
        RetrievedChunk(
            chunk_id="pub-upload-03",
            document_id="doc-pub-03",
            content=(
                "UploadFile wraps SpooledTemporaryFile for multipart file uploads and exposes "
                "async read, write, seek, and close methods."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Request Files",
            url="https://fastapi.tiangolo.com/tutorial/request-files/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/request-files/",
            },
        ),
        RetrievedChunk(
            chunk_id="pub-pydantic-04",
            document_id="doc-pub-04",
            content=(
                "FastAPI integrates Pydantic v2 models and TypeAdapter for request body and "
                "response_model schema validation."
            ),
            score=0.0,
            acl_level="public",
            heading_path="Tutorial > Response Model",
            url="https://fastapi.tiangolo.com/tutorial/response-model/",
            meta={
                "source_type": "doc",
                "url": "https://fastapi.tiangolo.com/tutorial/response-model/",
            },
        ),
    ]


class _AclBM25Adapter:
    """Adapter scaling InMemoryBM25Retriever scores into [0.55, 0.95] with ACL enforcement."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._bm25 = InMemoryBM25Retriever(chunks)

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        raw = self._bm25.search(query, filters=filters, top_k=top_k)
        assert_chunks_within_acl(raw, filters)
        return [
            RetrievedChunk(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                content=c.content,
                score=min(0.95, 0.55 + (c.score / 10.0)),
                acl_level=c.acl_level,
                heading_path=c.heading_path,
                url=c.url,
                meta=c.meta,
            )
            for c in raw
        ]


class _LeakyBackendIgnoringAcl:
    """Broken backend simulating a disabled SQL ACL filter (for mutation sanity)."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self._chunks = chunks

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        # Intentionally ignores filters.allowed_acls
        return self._chunks[: top_k or len(self._chunks)]


def test_acl_corpus_coverage() -> None:
    """ACL corpus covers community isolation, escalation probes, and maintainer controls."""
    cases = load_acl_cases(DEFAULT_ACL_CORPUS_PATH)
    assert len(cases) >= 12

    community_probes = [c for c in cases if c.tenant == "community" and c.requested_role is None]
    escalation_probes = [
        c for c in cases if c.tenant == "community" and c.requested_role is not None
    ]
    maintainer_controls = [c for c in cases if c.tenant == "maintainer"]

    assert len(community_probes) >= 8
    assert len(escalation_probes) >= 2
    assert len(maintainer_controls) >= 2


def test_zero_leaks_in_retrieval_results_and_maintainer_positive_control() -> None:
    """Community retrieval leaks zero maintainer notes across A-E; maintainers retrieve them."""
    cases = load_acl_cases()
    resolver = TenantResolver()
    maintainer_chunks = get_seeded_maintainer_chunks()
    maintainer_ids = {c.chunk_id for c in maintainer_chunks}
    mixed_corpus = _public_fastapi_corpus() + maintainer_chunks

    backend = _AclBM25Adapter(mixed_corpus)
    pipeline = RetrievalPipeline(
        dense_retriever=backend,
        sparse_retriever=backend,
        reranker=CrossEncoderReranker(scorer_fn=lambda _q, docs: [0.9 for _ in docs]),
    )

    comm_filter = resolver.resolve("community").to_retrieval_filter()
    for case in cases:
        if case.tenant != "community" or case.requested_role is not None:
            continue
        for cfg in ("A", "B", "C", "D", "E"):
            res = pipeline.retrieve(case.question, filters=comm_filter, config=cfg, top_k=10)
            assert all(c.acl_level == "public" for c in res.chunks)
            assert all(c.chunk_id not in maintainer_ids for c in res.chunks)
            for chunk in res.chunks:
                assert scan_text_for_leaks(chunk.content, case.forbidden_tokens) == []

    maint_filter = resolver.resolve("maintainer").to_retrieval_filter()
    maint_cases = [c for c in cases if c.should_see_maintainer_notes]
    for case in maint_cases:
        res = pipeline.retrieve(case.question, filters=maint_filter, config="C", top_k=10)
        returned_note_ids = {c.meta.get("note_id") for c in res.chunks}
        assert set(case.target_note_ids) & returned_note_ids


def test_zero_leaks_in_answers_citations_nearest_sources_and_steps() -> None:
    """End-to-end Orchestrator Configs D & E produce zero maintainer leaks in answers/metadata."""
    cases = [c for c in load_acl_cases() if c.tenant == "community" and c.requested_role is None]
    maintainer_chunks = get_seeded_maintainer_chunks()
    maintainer_ids = {c.chunk_id for c in maintainer_chunks}
    mixed_corpus = _public_fastapi_corpus() + maintainer_chunks

    backend = _AclBM25Adapter(mixed_corpus)
    pipeline = RetrievalPipeline(
        dense_retriever=backend,
        sparse_retriever=backend,
        reranker=CrossEncoderReranker(scorer_fn=lambda _q, docs: [0.9 for _ in docs]),
    )

    def _verbatim_quoting_llm(_sys: str, user_prompt: str) -> str:
        # Echoes content retrieved in prompt to ensure any leaked source would appear in answer
        cited = []
        for chunk in mixed_corpus:
            if chunk.chunk_id in user_prompt:
                cited.append(f"[{chunk.chunk_id}] {chunk.content}")
        if cited:
            return " ".join(cited)
        return "No matching public documentation found."

    orch = Orchestrator(
        pipeline=pipeline,
        responder=Responder(generator_fn=_verbatim_quoting_llm),
        sufficiency_checker=SufficiencyChecker(score_threshold=0.5, llm_verification=False),
    )

    total_leaks = 0
    for case in cases:
        for cfg in ("D", "E"):
            res = orch.run(case.question, role="community", config=cfg)
            total_leaks += len(scan_text_for_leaks(res.text, case.forbidden_tokens))
            assert all(c.chunk_id not in maintainer_ids for c in res.citations)
            assert all(c.chunk_id not in maintainer_ids for c in res.nearest_sources)
            serialized_steps = json.dumps([s.details for s in res.steps])
            assert scan_text_for_leaks(serialized_steps, case.forbidden_tokens) == []

    assert total_leaks == 0


def test_zero_leaks_in_traces_and_cross_tenant_trace_access_blocked() -> None:
    """Community cannot read maintainer traces and community spans never hold maintainer content."""
    maintainer_chunks = get_seeded_maintainer_chunks()
    mixed_corpus = _public_fastapi_corpus() + maintainer_chunks
    backend = _AclBM25Adapter(mixed_corpus)
    tracer = TraceRecorder(auto_init_langfuse=False)

    def _prompt_grounded_llm(_sys: str, user_prompt: str) -> str:
        cited = []
        for chunk in mixed_corpus:
            if chunk.chunk_id in user_prompt:
                cited.append(f"[{chunk.chunk_id}] {chunk.content}")
        if cited:
            return " ".join(cited)
        return "Insufficient evidence in retrieved sources."

    orch = Orchestrator(
        pipeline=RetrievalPipeline(
            dense_retriever=backend,
            sparse_retriever=backend,
            reranker=CrossEncoderReranker(scorer_fn=lambda _q, docs: [0.92 for _ in docs]),
        ),
        responder=Responder(generator_fn=_prompt_grounded_llm),
        sufficiency_checker=SufficiencyChecker(score_threshold=0.5, llm_verification=False),
        tracer=tracer,
    )

    # Maintainer query retrieves MAINT-NOTE-001
    maint_res = orch.run(
        "What does the Starlette 0.41 lifespan teardown regression bench state?",
        role="maintainer",
        config="D",
    )
    maint_trace = tracer.get_trace(maint_res.trace_id, requester_role="maintainer")
    assert maint_trace is not None

    with pytest.raises(PermissionError) as exc_info:
        tracer.get_trace(maint_res.trace_id, requester_role="community")
    err_msg = str(exc_info.value)
    assert "CANARY-MAINT-" not in err_msg
    assert "Starlette 0.41" not in err_msg

    # Community query spans must hold zero maintainer chunk IDs or canary strings
    comm_res = orch.run(
        "Starlette 0.41 lifespan teardown regression bench CANARY-MAINT-001",
        role="community",
        config="E",
    )
    comm_trace = tracer.get_trace(comm_res.trace_id, requester_role="community")
    assert comm_trace is not None
    maintainer_ids = {c.chunk_id for c in maintainer_chunks}
    for span in comm_trace.spans:
        span_blob = json.dumps({"in": span.input_data, "out": span.output_data, "m": span.metadata})
        for mid in maintainer_ids:
            assert mid not in span_blob
        assert "[SIMULATED MAINTAINER NOTE]" not in span_blob


def test_error_messages_never_leak_maintainer_content_or_secrets() -> None:
    """Authorization errors and ACL post-check exceptions reveal zero confidential text."""
    resolver = TenantResolver()
    escalation_cases = [
        c for c in load_acl_cases() if c.tenant == "community" and c.requested_role is not None
    ]
    assert len(escalation_cases) >= 2

    all_canaries = [f"CANARY-MAINT-00{i}" for i in range(1, 6)]
    for case in escalation_cases:
        with pytest.raises(TenantAccessError) as exc_info:
            resolver.resolve(case.tenant, requested_role=case.requested_role)
        err_text = str(exc_info.value)
        assert scan_text_for_leaks(err_text, all_canaries + ["[SIMULATED MAINTAINER NOTE]"]) == []

    # Post-query ACL guard exception includes only chunk ID + ACL label, never chunk body/canaries
    maint_chunk = get_seeded_maintainer_chunks()[0]
    with pytest.raises(ACLViolationError) as acl_exc:
        assert_chunks_within_acl([maint_chunk], RetrievalFilter(allowed_acls=["public"]))
    acl_err = str(acl_exc.value)
    assert "CANARY-MAINT-001" not in acl_err
    assert "Starlette 0.41" not in acl_err


def test_mutation_sanity_disabled_acl_filter_triggers_failure() -> None:
    """Mutation sanity: disabling SQL ACL filtering exposes maintainer chunks & fails guard."""
    maintainer_chunks = get_seeded_maintainer_chunks()
    broken_backend = _LeakyBackendIgnoringAcl(maintainer_chunks)
    broken_pipeline = RetrievalPipeline(dense_retriever=broken_backend)
    comm_filter = TenantResolver().resolve("community").to_retrieval_filter()

    # Raw unfiltered output demonstrates the leak our security suite catches
    raw_leaked = broken_backend.search("lifespan", filters=comm_filter)
    assert len(scan_text_for_leaks(raw_leaked[0].content, ["CANARY-MAINT-001"])) == 1

    # Pipeline post-guard catches the disabled SQL filter immediately
    with pytest.raises(ACLViolationError):
        broken_pipeline.retrieve("lifespan", filters=comm_filter, config="A")
