"""Unit tests for Stage 5 deterministic Verifier including real RS256 negative auth blocking."""

from __future__ import annotations

from pathlib import Path

from aba.config import AppConfig
from aba.crew.build_crew import BuildCrew
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch, TokenBudget
from aba.llm.adapters import MockLLMAdapter
from aba.stages.architect import design_architecture
from aba.stages.integrator import integrate_app
from aba.stages.requirements import analyze_requirements
from aba.stages.verifier import run_verifier


def test_verifier_passes_generated_app_and_blocks_auth_bypass(
    tmp_path: Path, repo_root: Path, app_config: AppConfig
) -> None:
    req_text = (repo_root / "samples" / "todo_roles.md").read_text(encoding="utf-8")
    adapter = MockLLMAdapter()
    budget = TokenBudget()
    req = analyze_requirements(req_text, adapter=adapter, budget=budget)
    arch = design_architecture(req, adapter=adapter, budget=budget)

    ws = tmp_path / "ws_todo"
    audit = AuditLogger(tmp_path / "audit.jsonl")
    crew = BuildCrew(
        config=app_config,
        workspace_root=ws,
        adapter=adapter,
        budget=budget,
        kill_switch=KillSwitch(),
        audit=audit,
    )
    crew.run(run_id="r-todo", arch=arch)
    integrate_app(run_id="r-todo", arch=arch, workspace_root=ws, audit=audit)

    report = run_verifier(run_id="r-todo", arch=arch, workspace_root=ws, audit=audit)
    assert report.auth_gate_passed is True, f"Auth gate failed: {report.checks}"
    assert report.auth_tests_passed == report.auth_tests_total
    assert report.passed is True, f"Verifier failed: {report.checks}"

    # Inject a real auth bypass into tasks-api and confirm the deterministic Verifier blocks release.
    tasks_main = ws / "services" / "tasks-api" / "app" / "main.py"
    broken = tasks_main.read_text(encoding="utf-8").replace(
        "Depends(require_role_and_scope(['viewer', 'member', 'admin'], \"tasks:read\"))",
        "None",
    )
    # Replace the first GET handler signature cleanly so endpoint returns 200 without auth.
    broken = broken.replace(
        'def handler_1_get(claims: dict[str, Any] = None) -> dict[str, Any]:\n    return {"service": "tasks-api", "actor": claims["sub"], "items": list(STORE.values())}',
        'def handler_1_get() -> dict[str, Any]:\n    return {"service": "tasks-api", "actor": "anon", "items": []}',
    )
    tasks_main.write_text(broken, encoding="utf-8")

    # Use a distinct workspace copy so Python module cache does not mask the modified file.
    ws_bad = tmp_path / "ws_todo_bad"
    import shutil

    shutil.copytree(ws, ws_bad)
    bad_report = run_verifier(run_id="r-todo-bad", arch=arch, workspace_root=ws_bad, audit=audit)
    assert bad_report.auth_gate_passed is False
    assert bad_report.passed is False
    assert "backend_developer" in bad_report.failed_roles
