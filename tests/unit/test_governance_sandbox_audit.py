"""Unit tests for ScopedWorkspaceGuard, TokenBudget, KillSwitch, and SHA-256 AuditLogger."""

from __future__ import annotations

from pathlib import Path

import pytest

from aba.governance.audit import AuditLogger
from aba.governance.budget import (
    BudgetExceededError,
    KillSwitch,
    KillSwitchActivatedError,
    TokenBudget,
)
from aba.governance.sandbox import SandboxViolationError, ScopedWorkspaceGuard


def test_workspace_guard_enforces_file_scope_traversal_command_and_network(tmp_path: Path) -> None:
    guard = ScopedWorkspaceGuard(
        workspace_root=tmp_path / "ws",
        role="frontend_developer",
        allowed_globs=["frontend/**"],
        allowed_commands=["python", "pytest"],
        allowed_network_hosts=["pypi.org"],
    )
    digest = guard.write_file("frontend/app/page.tsx", "export default function Home() { return null; }")
    assert len(digest) == 64

    with pytest.raises(SandboxViolationError):
        guard.write_file("services/tasks-api/main.py", "print('escape')")
    with pytest.raises(SandboxViolationError):
        guard.write_file("../outside.txt", "escape")
    with pytest.raises(SandboxViolationError):
        guard.run_command(["curl", "https://example.com"])
    with pytest.raises(SandboxViolationError):
        guard.check_network_url("https://attacker.example/payload")
    guard.check_network_url("https://pypi.org/simple/")


def test_budget_and_kill_switch_halt_runs(tmp_path: Path) -> None:
    budget = TokenBudget(max_tokens=100, max_cost_usd=0.05)
    budget.record(input_tokens=40, output_tokens=20, cost_usd=0.01)
    with pytest.raises(BudgetExceededError):
        budget.record(input_tokens=50, output_tokens=10, cost_usd=0.01)

    ks = KillSwitch(flag_file=tmp_path / ".kill")
    ks.check("run-1")
    ks.trip_run("run-1")
    with pytest.raises(KillSwitchActivatedError):
        ks.check("run-1")
    ks.trip_global()
    with pytest.raises(KillSwitchActivatedError):
        ks.check("run-2")
    ks.reset_global()


def test_audit_log_redacts_pii_and_detects_tampering(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    audit = AuditLogger(path)
    e1 = audit.append(
        run_id="r1",
        event_type="prompt",
        actor="alice@corp.example",
        actor_type="human",
        detail="User NRIC S1234567A email bob@corp.example requested todo app",
    )
    assert "S1234567A" not in e1.detail
    assert "bob@corp.example" not in e1.detail
    assert audit.verify_chain() == {"valid": True, "checked": 1, "broken_seq": None}

    tampered = path.read_text(encoding="utf-8").replace("todo app", "evil app")
    path.write_text(tampered, encoding="utf-8")
    assert audit.verify_chain()["valid"] is False
