"""Unit tests for LLM Judge Rubric and Calibration Harness.

Verifies Cohen's kappa calculations, JSON judge output parsing, fail-closed error
handling, distinct-model enforcement, and calibration report formatting.
"""

import json
from unittest.mock import MagicMock

import pytest

from evals.judge.calibrate import (
    CalibrationExample,
    LLMJudge,
    are_models_distinct,
    compute_cohens_kappa,
    format_calibration_markdown,
    run_calibration,
)
from router.router import RouterExhausted


def test_cohens_kappa_perfect_partial_and_degenerate_agreement():
    """Verify Cohen's kappa across perfect, partial, and zero-variance cases."""
    perfect = compute_cohens_kappa([1, 0, 1, 0], [1, 0, 1, 0])
    assert perfect.raw_agreement == 1.0
    assert perfect.cohens_kappa == 1.0

    # Hand-computed partial agreement:
    # tp=2, fn=1, fp=1, tn=2 -> p_o = 4/6, p_e = 0.5*0.5 + 0.5*0.5 = 0.5, kappa = 1/3
    partial = compute_cohens_kappa([1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 0, 1])
    assert partial.raw_agreement == pytest.approx(4.0 / 6.0)
    assert partial.cohens_kappa == pytest.approx(1.0 / 3.0)
    assert partial.confusion_matrix == {"tp": 2, "fp": 1, "tn": 2, "fn": 1}

    degenerate = compute_cohens_kappa([1, 1, 1], [1, 1, 1])
    assert degenerate.raw_agreement == 1.0
    assert degenerate.cohens_kappa == 1.0

    with pytest.raises(ValueError):
        compute_cohens_kappa([1, 0], [1])
    with pytest.raises(ValueError):
        compute_cohens_kappa([1, 2], [1, 0])


def test_llm_judge_parsing_and_fail_closed():
    """Verify fenced JSON parsing and fail-closed defaults on parse/router errors."""
    fenced_json = (
        '```json\n{"faithfulness": 1, "correctness": 0, '
        '"unsupported_claims": [], "contradictions": ["missed key fact"], '
        '"rationale": "Partial answer."}\n```'
    )
    judge = LLMJudge(judge_fn=lambda _s, _u: fenced_json)
    parsed = judge.score("Q?", ["src1"], "ans", ["fact1"])
    assert parsed.parse_ok is True
    assert parsed.faithfulness == 1
    assert parsed.correctness == 0
    assert parsed.contradictions == ["missed key fact"]

    bad_judge = LLMJudge(judge_fn=lambda _s, _u: "not valid json")
    failed = bad_judge.score("Q?", ["src1"], "ans", ["fact1"])
    assert failed.parse_ok is False
    assert failed.faithfulness == 0
    assert failed.correctness == 0

    mock_router = MagicMock()
    mock_router.call.side_effect = RouterExhausted("providers down")
    router_judge = LLMJudge(router=mock_router)
    exhausted = router_judge.score("Q?", ["src1"], "ans", ["fact1"])
    assert exhausted.parse_ok is False
    assert exhausted.faithfulness == 0
    assert exhausted.correctness == 0


def test_run_calibration_and_markdown_report():
    """Verify calibration computes agreement stats, tracks disagreements, and renders Markdown."""
    examples = [
        CalibrationExample(
            case_id="C-1",
            question="Q1",
            sources=["S1"],
            answer="A1",
            key_facts=["K1"],
            human_faithfulness=1,
            human_correctness=1,
        ),
        CalibrationExample(
            case_id="C-2",
            question="Q2",
            sources=["S2"],
            answer="A2",
            key_facts=["K2"],
            human_faithfulness=0,
            human_correctness=0,
        ),
        CalibrationExample(
            case_id="C-3",
            question="Q3",
            sources=["S3"],
            answer="A3",
            key_facts=["K3"],
            human_faithfulness=1,
            human_correctness=1,
        ),
        CalibrationExample(
            case_id="C-4",
            question="Q4",
            sources=["S4"],
            answer="A4",
            key_facts=["K4"],
            human_faithfulness=0,
            human_correctness=1,
        ),
    ]

    # Agrees on C-1, C-2, C-3; disagrees on C-4 faithfulness (judge=1 vs human=0)
    scripted = [
        json.dumps({"faithfulness": 1, "correctness": 1, "rationale": "ok"}),
        json.dumps({"faithfulness": 0, "correctness": 0, "rationale": "unsupported"}),
        json.dumps({"faithfulness": 1, "correctness": 1, "rationale": "ok"}),
        json.dumps({"faithfulness": 1, "correctness": 1, "rationale": "lenient"}),
    ]
    idx = {"i": 0}

    def scripted_judge(_s: str, _u: str) -> str:
        out = scripted[idx["i"]]
        idx["i"] += 1
        return out

    judge = LLMJudge(judge_fn=scripted_judge, rubric_version="rubric_v1")
    report = run_calibration(examples, judge=judge)

    assert report.models_distinct is True
    assert report.faithfulness.raw_agreement == pytest.approx(0.75)
    assert report.correctness.raw_agreement == pytest.approx(1.0)
    assert len(report.disagreements) == 1
    assert report.disagreements[0]["case_id"] == "C-4"

    md = format_calibration_markdown(report)
    assert "rubric_v1" in md
    assert "mistralai/mistral-7b-instruct:free" in md
    assert "Cohen's kappa" in md
    assert "C-4" in md


def test_are_models_distinct_detects_same_model():
    """Verify distinct model enforcement catches identical generator and judge IDs."""
    assert are_models_distinct("llama-3", "mistral-7b") is True
    assert are_models_distinct("llama-3", "llama-3") is False
