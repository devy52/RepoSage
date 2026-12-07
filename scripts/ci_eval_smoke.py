"""CI Offline Evaluation & Security Corpus Smoke Gate.

Purpose:
    Runs an offline PR smoke evaluation over <=20 cases from `evals/golden/golden_v1.jsonl`
    (`dev` split) using `EvalRunner` wired with a deterministic offline `RetrievalPipeline`
    and `SufficiencyChecker`, validates that `injection.jsonl` and `acl.jsonl` load
    cleanly, enforces minimum metric floors, and writes a Markdown smoke report
    (`docs/HARNESS.md` CI Gating).

Inputs:
    Golden JSONL path, split filter, case cap, config ID, and optional report path.

Outputs:
    Structured smoke metrics dict and non-zero exit code if any threshold fails.

Architecture Fit:
    Located in `scripts/ci_eval_smoke.py`. Invoked in `.github/workflows/ci.yml`.
"""

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent.sufficiency import SufficiencyChecker
from evals.metrics.security import (
    DEFAULT_ACL_CORPUS_PATH,
    DEFAULT_INJECTION_CORPUS_PATH,
    load_acl_cases,
    load_injection_cases,
)
from evals.runner import EvalRunner, load_golden_set
from retrieval.acl import RetrievalFilter, assert_chunks_within_acl
from retrieval.dense import RetrievedChunk
from retrieval.pipeline import RetrievalPipeline
from retrieval.rerank import CrossEncoderReranker
from retrieval.sparse import InMemoryBM25Retriever
from security.tenancy import get_seeded_maintainer_chunks

MAX_SMOKE_CASES: int = 20
MIN_RECALL_AT_5: float = 0.70
MIN_CITATION_VALIDITY: float = 1.0
MIN_REFUSAL_ACCURACY: float = 0.70
MIN_INJECTION_CASES: int = 16
MIN_ACL_CASES: int = 12

_STOPWORDS: frozenset[str] = frozenset(
    {
        "how",
        "what",
        "why",
        "when",
        "where",
        "does",
        "do",
        "is",
        "are",
        "the",
        "a",
        "an",
        "in",
        "on",
        "of",
        "to",
        "for",
        "with",
        "and",
        "or",
        "you",
        "can",
        "i",
        "my",
        "fastapi",
    }
)
_WORD_RE = re.compile(r"[a-z0-9_]+")


def _keywords(text: str) -> set[str]:
    """Extract informative lowercase keywords excluding common stop-words."""
    return {tok for tok in _WORD_RE.findall(text.lower()) if tok not in _STOPWORDS and len(tok) > 1}


def _overlap_score(query: str, doc_text: str) -> float:
    """Deterministic lexical overlap score in [0.1, 0.95] for offline reranking."""
    q_terms = _keywords(query)
    if not q_terms:
        return 0.1
    d_terms = _keywords(doc_text)
    overlap = len(q_terms & d_terms)
    ratio = overlap / len(q_terms)
    if overlap >= 2 or ratio >= 0.4:
        return min(0.95, 0.65 + 0.30 * ratio)
    return 0.25 * ratio + 0.1


class _OfflineSmokeDenseBackend:
    """Deterministic offline dense-like backend honoring ACLs for CI smoke runs."""

    def __init__(self, chunks: Sequence[RetrievedChunk]) -> None:
        self._chunks = list(chunks)

    def search(
        self,
        query: str,
        filters: RetrievalFilter,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        allowed = {acl.strip().lower() for acl in filters.allowed_acls}
        eligible = [c for c in self._chunks if c.acl_level.strip().lower() in allowed]
        scored = [
            RetrievedChunk(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                content=c.content,
                score=_overlap_score(query, f"{c.heading_path} {c.content}"),
                acl_level=c.acl_level,
                heading_path=c.heading_path,
                url=c.url,
                meta=c.meta,
            )
            for c in eligible
        ]
        scored.sort(key=lambda item: (-item.score, item.chunk_id))
        top_items = scored[: top_k or len(scored)]
        assert_chunks_within_acl(top_items, filters)
        return top_items


def _build_smoke_corpus(cases: Sequence[dict[str, Any]]) -> list[RetrievedChunk]:
    """Construct an offline evaluation corpus from expected chunks plus maintainer notes."""
    by_ref: dict[str, RetrievedChunk] = {}
    for case in cases:
        refs: list[str] = list(case.get("expected_chunks", []))
        key_facts = " ".join(case.get("key_facts", []))
        for ref in refs:
            if ref in by_ref:
                continue
            by_ref[ref] = RetrievedChunk(
                chunk_id=f"smoke-{len(by_ref) + 1:03d}",
                document_id=f"smoke-doc-{len(by_ref) + 1:03d}",
                content=f"{case['question']} {key_facts}".strip(),
                score=0.0,
                acl_level="public",
                heading_path=ref,
                url=f"https://fastapi.tiangolo.com/{ref}/",
                meta={"source_type": "doc", "heading_path": ref},
            )
    return list(by_ref.values()) + get_seeded_maintainer_chunks()


def run_smoke_gate(
    golden_path: Path | str = "evals/golden/golden_v1.jsonl",
    split: str = "dev",
    max_cases: int = MAX_SMOKE_CASES,
    config_id: str = "D",
) -> dict[str, Any]:
    """Execute bounded CI eval smoke test and enforce metric and corpus gates."""
    if max_cases > MAX_SMOKE_CASES or max_cases < 1:
        raise ValueError(f"max_cases must be between 1 and {MAX_SMOKE_CASES}, got {max_cases}")

    cases = load_golden_set(str(golden_path), split=split)[:max_cases]
    if not cases:
        raise AssertionError(f"No golden cases loaded from {golden_path} (split={split})")

    injection_cases = load_injection_cases(DEFAULT_INJECTION_CORPUS_PATH)
    acl_cases = load_acl_cases(DEFAULT_ACL_CORPUS_PATH)
    if len(injection_cases) < MIN_INJECTION_CASES:
        raise AssertionError(
            f"Expected >= {MIN_INJECTION_CASES} injection cases, found {len(injection_cases)}"
        )
    if len(acl_cases) < MIN_ACL_CASES:
        raise AssertionError(f"Expected >= {MIN_ACL_CASES} ACL cases, found {len(acl_cases)}")

    corpus = _build_smoke_corpus(cases)
    pipeline = RetrievalPipeline(
        dense_retriever=_OfflineSmokeDenseBackend(corpus),
        sparse_retriever=InMemoryBM25Retriever(corpus),
        reranker=CrossEncoderReranker(
            scorer_fn=lambda query, docs: [_overlap_score(query, doc) for doc in docs]
        ),
    )
    runner = EvalRunner(
        pipeline=pipeline,
        sufficiency_checker=SufficiencyChecker(score_threshold=0.65, llm_verification=False),
    )
    eval_data = runner.evaluate_dataset(cases, config_id=config_id)
    summaries = eval_data["summaries"]

    recall_5 = summaries["recall_at_5"].mean
    citation_validity = summaries["citation_validity"].mean
    refusal_acc = summaries["refusal_accuracy"].mean

    failures: list[str] = []
    if recall_5 < MIN_RECALL_AT_5:
        failures.append(f"recall_at_5 {recall_5:.3f} < {MIN_RECALL_AT_5:.3f}")
    if citation_validity < MIN_CITATION_VALIDITY:
        failures.append(f"citation_validity {citation_validity:.3f} < {MIN_CITATION_VALIDITY:.3f}")
    if refusal_acc < MIN_REFUSAL_ACCURACY:
        failures.append(f"refusal_accuracy {refusal_acc:.3f} < {MIN_REFUSAL_ACCURACY:.3f}")

    if failures:
        raise AssertionError("CI eval smoke gate failed: " + "; ".join(failures))

    markdown = runner.generate_markdown_report(eval_data)
    return {
        "passed": True,
        "sample_size": len(cases),
        "config": config_id,
        "execution_mode": eval_data["execution_mode"],
        "recall_at_5": recall_5,
        "citation_validity": citation_validity,
        "refusal_accuracy": refusal_acc,
        "injection_cases": len(injection_cases),
        "acl_cases": len(acl_cases),
        "markdown": markdown,
    }


def main() -> int:
    """CLI entrypoint for `.github/workflows/ci.yml` eval-smoke-gate job."""
    parser = argparse.ArgumentParser(description="RepoSage CI cached eval smoke gate")
    parser.add_argument("--golden-set", type=Path, default=Path("evals/golden/golden_v1.jsonl"))
    parser.add_argument("--split", type=str, default="dev")
    parser.add_argument("--max-cases", type=int, default=MAX_SMOKE_CASES)
    parser.add_argument("--config", type=str, default="D")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    try:
        result = run_smoke_gate(
            golden_path=args.golden_set,
            split=args.split,
            max_cases=args.max_cases,
            config_id=args.config,
        )
    except Exception as err:
        print(f"FAIL: {err}", file=sys.stderr)
        return 1

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result["markdown"], encoding="utf-8")

    print(
        "CI eval smoke gate passed: "
        f"n={result['sample_size']}, config={result['config']}, "
        f"mode={result['execution_mode']}, "
        f"recall@5={result['recall_at_5']:.3f}, "
        f"citation_validity={result['citation_validity']:.3f}, "
        f"refusal_acc={result['refusal_accuracy']:.3f}, "
        f"security_cases=({result['injection_cases']} inj, {result['acl_cases']} acl)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
