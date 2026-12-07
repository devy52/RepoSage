"""Evaluation Report Listing Endpoint (`GET /v1/eval/runs`)."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.deps import AppServices, get_services
from api.schemas import EvalRunsResponse, EvalRunSummarySchema

router = APIRouter(prefix="/v1", tags=["eval"])


@router.get("/eval/runs", response_model=EvalRunsResponse)
def list_eval_runs(
    services: Annotated[AppServices, Depends(get_services)],
) -> EvalRunsResponse:
    """Return recorded ablation run summaries from `evals/reports/ablation.json`."""
    report_path = services.eval_report_path
    if not report_path.exists():
        return EvalRunsResponse(runs=[])

    raw: Any = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return EvalRunsResponse(runs=[])

    raw_runs = raw.get("runs", {})
    runs: list[EvalRunSummarySchema] = []
    if isinstance(raw_runs, dict):
        for cfg_key in raw.get("configs", list(raw_runs.keys())):
            item = raw_runs.get(cfg_key)
            if not isinstance(item, dict):
                continue
            runs.append(
                EvalRunSummarySchema(
                    config=str(item.get("config", cfg_key)),
                    execution_mode=str(item.get("execution_mode", "dry_run")),
                    sample_size=int(item.get("sample_size", 0)),
                    timestamp=str(item.get("timestamp", "")),
                    summaries=item.get("summaries", {}),
                )
            )

    return EvalRunsResponse(
        timestamp=raw.get("timestamp"),
        execution_mode=raw.get("execution_mode"),
        sample_size=int(raw.get("sample_size", 0)),
        runs=runs,
    )
