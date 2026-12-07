"""Unit Tests for CI Import Boundary & Eval Smoke Gate Scripts (T5.2)."""

from pathlib import Path

import yaml

from scripts.check_imports import check_repository_imports
from scripts.ci_eval_smoke import MAX_SMOKE_CASES, run_smoke_gate


def test_repository_import_boundaries_have_zero_violations() -> None:
    """Live RepoSage repository satisfies every architectural dependency rule."""
    assert check_repository_imports(Path(".")) == []


def test_import_checker_catches_forbidden_cross_layer_imports(tmp_path: Path) -> None:
    """Synthetic violations in `api/` and `evals/` are detected and reported cleanly."""
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "bad.py").write_text("import sqlalchemy\n", encoding="utf-8")

    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "bad_orch.py").write_text(
        "from agent.orchestrator import Orchestrator\n", encoding="utf-8"
    )
    (tmp_path / "evals" / "bad_api.py").write_text("from api.main import app\n", encoding="utf-8")

    violations = check_repository_imports(tmp_path)
    assert len(violations) == 3
    assert any("api/bad.py:1" in item and "sqlalchemy" in item for item in violations)
    assert any("evals/bad_orch.py:1" in item and "Orchestrator" in item for item in violations)
    assert any("evals/bad_api.py:1" in item and "api" in item for item in violations)


def test_github_workflow_yaml_contains_expected_jobs() -> None:
    """CI workflow YAML parses cleanly and includes all required validation jobs."""
    workflow_path = Path(".github/workflows/ci.yml")
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert set(data["jobs"].keys()) == {
        "python-lint-and-architecture",
        "python-tests-and-security",
        "eval-smoke-gate",
        "web-build",
    }


def test_ci_eval_smoke_gate_passes_on_dev_subset() -> None:
    """PR smoke gate evaluates <=20 dev cases plus security corpora and meets metric floors."""
    result = run_smoke_gate()
    assert result["passed"] is True
    assert 1 <= result["sample_size"] <= MAX_SMOKE_CASES
    assert result["citation_validity"] == 1.0
    assert result["injection_cases"] >= 16
    assert result["acl_cases"] >= 12
