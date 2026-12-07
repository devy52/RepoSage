"""Architectural Import-Boundary Checker Module.

Purpose:
    Enforces layer dependency rules documented in `docs/CODEBASE_MAP.md` and
    `ADR-014` using Python's stdlib `ast` module so architectural violations fail
    fast in CI:
    - `retrieval/` -> never imports `agent`, `api`, `evals`, or `router`
    - `api/` -> never imports `sqlalchemy`, `psycopg`, or `db` (no direct SQL)
    - `security/` -> never imports `agent`, `api`, or `evals`
    - `evals/` -> never imports `api`, `agent.tracing`, or `Orchestrator` runtime

Inputs:
    Repository root path.

Outputs:
    Zero exit code when clean, or non-zero exit with `path:line` violation list.

Architecture Fit:
    Located in `scripts/check_imports.py`. Invoked in `.github/workflows/ci.yml`
    and `make lint`.
"""

import argparse
import ast
import sys
from pathlib import Path

FORBIDDEN_IMPORTS_BY_PACKAGE: dict[str, frozenset[str]] = {
    "retrieval": frozenset({"agent", "api", "evals", "router"}),
    "api": frozenset({"sqlalchemy", "psycopg", "db"}),
    "security": frozenset({"agent", "api", "evals"}),
    "evals": frozenset({"api"}),
}

FORBIDDEN_EVALS_AGENT_MODULES: frozenset[str] = frozenset({"agent.tracing"})
FORBIDDEN_EVALS_ORCHESTRATOR_SYMBOLS: frozenset[str] = frozenset(
    {
        "Orchestrator",
        "OrchestratorResult",
        "ALLOWED_TRANSITIONS",
        "IllegalTransitionError",
        "StepLimitExceededError",
    }
)


def _check_file_imports(py_file: Path, package_name: str, rel_path: str) -> list[str]:
    """Inspect a single Python module's AST for forbidden cross-layer imports."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    forbidden_roots = FORBIDDEN_IMPORTS_BY_PACKAGE.get(package_name, frozenset())
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in forbidden_roots or (
                    package_name == "evals" and alias.name in FORBIDDEN_EVALS_AGENT_MODULES
                ):
                    violations.append(
                        f"{rel_path}:{node.lineno} imports forbidden module '{alias.name}' "
                        f"(disallowed in '{package_name}/')"
                    )
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            root = node.module.split(".", 1)[0]
            if root in forbidden_roots or (
                package_name == "evals" and node.module in FORBIDDEN_EVALS_AGENT_MODULES
            ):
                violations.append(
                    f"{rel_path}:{node.lineno} imports forbidden module '{node.module}' "
                    f"(disallowed in '{package_name}/')"
                )
            elif package_name == "evals" and node.module == "agent.orchestrator":
                for alias in node.names:
                    if alias.name == "*" or alias.name in FORBIDDEN_EVALS_ORCHESTRATOR_SYMBOLS:
                        violations.append(
                            f"{rel_path}:{node.lineno} imports forbidden runtime symbol "
                            f"'{alias.name}' from '{node.module}' (ADR-014)"
                        )

    return violations


def check_repository_imports(repo_root: Path = Path(".")) -> list[str]:
    """Scan architectural layers under `repo_root` and return any dependency violations."""
    violations: list[str] = []
    for package_name in sorted(FORBIDDEN_IMPORTS_BY_PACKAGE):
        pkg_dir = repo_root / package_name
        if not pkg_dir.exists() or not pkg_dir.is_dir():
            continue

        for py_file in sorted(pkg_dir.rglob("*.py")):
            rel_path = py_file.relative_to(repo_root).as_posix()
            violations.extend(_check_file_imports(py_file, package_name, rel_path))

    return violations


def main() -> int:
    """CLI entrypoint returning 0 on clean boundaries and 1 on violations."""
    parser = argparse.ArgumentParser(description="Check RepoSage layer import boundaries")
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository root directory")
    args = parser.parse_args()

    violations = check_repository_imports(args.root)
    if violations:
        for item in violations:
            print(f"ERROR: {item}", file=sys.stderr)
        return 1

    print("Import boundary check passed: 0 violations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
