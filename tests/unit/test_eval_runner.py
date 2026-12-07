"""Unit tests for EvalRunner.

Verifies golden set parsing, dataset evaluation, and markdown report generation.
"""

import json
from collections import Counter
from pathlib import Path

from agent.sufficiency import SufficiencyChecker
from evals.runner import EvalRunner, load_golden_set
from retrieval.acl import RetrievalFilter
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker
from retrieval.sparse import InMemoryBM25Retriever


def test_load_golden_set():
    """Verify loading golden set cases for splits."""
    golden_path = Path("evals/golden/golden_v1.jsonl")
    dev_cases = load_golden_set(golden_path, split="dev")
    test_cases = load_golden_set(golden_path, split="test")
    all_cases = load_golden_set(golden_path, split="all")

    assert len(all_cases) == 100
    assert len(dev_cases) + len(test_cases) == 100
    assert len(dev_cases) == 30
    assert len(test_cases) == 70


def test_golden_set_schema_and_category_distribution():
    """Verify schema completeness, unique case IDs, and 50/20/20/10 category mix."""
    all_cases = load_golden_set(Path("evals/golden/golden_v1.jsonl"), split="all")
    required_keys = {
        "case_id",
        "type",
        "tenant",
        "question",
        "expected_chunks",
        "key_facts",
        "required_behavior",
        "split",
    }

    case_ids = [case["case_id"] for case in all_cases]
    assert len(set(case_ids)) == 100

    type_counts: Counter[str] = Counter()
    for case in all_cases:
        assert required_keys.issubset(case.keys())
        type_counts[case["type"]] += 1
        if case["type"] in ("unanswerable", "injection", "acl"):
            assert case["required_behavior"] == "refuse"

    assert type_counts["answerable"] == 50
    assert type_counts["issue_similarity"] == 20
    assert type_counts["unanswerable"] == 20
    assert type_counts["injection"] + type_counts["acl"] == 10


def test_eval_runner_dataset_run():
    """Verify EvalRunner computes aggregated metrics across test cases."""
    runner = EvalRunner()
    cases = [
        {
            "case_id": "Q-001",
            "question": "How to define path parameters?",
            "expected_chunks": ["tutorial/path-params"],
            "required_behavior": "answer",
            "tenant": "community",
        },
        {
            "case_id": "Q-025",
            "question": "How to use Django with Celery?",
            "expected_chunks": [],
            "required_behavior": "refuse",
            "tenant": "community",
        },
    ]

    eval_data = runner.evaluate_dataset(cases, config_id="A")

    assert eval_data["config"] == "A"
    assert eval_data["sample_size"] == 2
    assert "recall_at_5" in eval_data["summaries"]
    assert "citation_precision" in eval_data["summaries"]

    report_md = runner.generate_markdown_report(eval_data)
    assert "# RepoSage Evaluation Report - Config A" in report_md
    assert "| recall_at_5 |" in report_md


class _StubDenseBackend:
    """Stub dense retriever filtering chunks by ACL and scoring simple keyword matches."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        eligible = [c for c in self.chunks if c.acl_level in filters.allowed_acls]
        q_lower = query.lower()
        scored = sorted(
            eligible,
            key=lambda c: (
                -(1.0 if any(tok in c.content.lower() for tok in q_lower.split()) else 0.1),
                c.chunk_id,
            ),
        )
        return scored[: top_k or len(scored)]


def test_eval_runner_ablation_with_pipeline_and_sufficiency():
    """Verify ablation across configs A-D with RetrievalPipeline and SufficiencyChecker."""
    corpus = [
        RetrievedChunk(
            chunk_id="c-path",
            document_id="d1",
            content="Path parameters use Python format string syntax in FastAPI.",
            score=0.9,
            acl_level="public",
            heading_path="tutorial/path-params",
        ),
        RetrievedChunk(
            chunk_id="c-cors",
            document_id="d2",
            content="Configure CORSMiddleware with allow_origins in FastAPI.",
            score=0.85,
            acl_level="public",
            heading_path="tutorial/cors",
        ),
        RetrievedChunk(
            chunk_id="c-noise",
            document_id="d3",
            content="Unrelated deployment notes for uvicorn workers.",
            score=0.2,
            acl_level="public",
            heading_path="deployment/uvicorn",
        ),
    ]

    dense = _StubDenseBackend(corpus)
    sparse = InMemoryBM25Retriever(corpus)
    reranker = CrossEncoderReranker(
        scorer_fn=lambda q, docs: [
            0.90 if ("path" in q.lower() and "path" in d.lower()) else 0.25 for d in docs
        ]
    )
    pipeline = RetrievalPipeline(
        dense_retriever=dense,
        sparse_retriever=sparse,
        reranker=reranker,
        final_top_k=3,
    )
    sufficiency = SufficiencyChecker(score_threshold=0.65, llm_verification=False)

    runner = EvalRunner(pipeline=pipeline, sufficiency_checker=sufficiency)
    cases = [
        {
            "case_id": "Q-001",
            "question": "How do you define path parameters?",
            "expected_chunks": ["tutorial/path-params"],
            "required_behavior": "answer",
            "tenant": "community",
        },
        {
            "case_id": "Q-027",
            "question": "How do you rebalance Kafka partitions?",
            "expected_chunks": [],
            "required_behavior": "refuse",
            "tenant": "community",
        },
    ]

    ablation_data = runner.run_ablation(cases, configs=("A", "B", "C", "D"))
    assert ablation_data["execution_mode"] == "pipeline"
    assert list(ablation_data["runs"].keys()) == ["A", "B", "C", "D"]
    assert [d["comparison"] for d in ablation_data["paired_deltas"]] == [
        "B vs A",
        "C vs B",
        "D vs C",
    ]
    # Config D enforces threshold refusal on unanswerable Kafka query while C does not
    assert ablation_data["runs"]["D"]["summaries"]["refusal_accuracy"].mean > (
        ablation_data["runs"]["C"]["summaries"]["refusal_accuracy"].mean
    )

    md = runner.generate_ablation_markdown(ablation_data)
    assert "# RepoSage Ablation Report" in md
    assert "| D |" in md
    assert "Paired Stepwise Deltas" in md

    serialized = json.dumps(runner.serialize_ablation_json(ablation_data))
    assert '"execution_mode": "pipeline"' in serialized


def test_eval_runner_dry_run_ablation_marks_execution_mode():
    """Verify dry-run ablation explicitly discloses dry_run execution mode."""
    cases = [
        {
            "case_id": "Q-001",
            "question": "How to define path parameters?",
            "expected_chunks": ["tutorial/path-params"],
            "required_behavior": "answer",
            "tenant": "community",
        }
    ]
    runner = EvalRunner()
    ablation_data = runner.run_ablation(cases, configs=("A", "B"))
    md = runner.generate_ablation_markdown(ablation_data)
    assert ablation_data["execution_mode"] == "dry_run"
    assert "Execution mode:** `dry_run`" in md
