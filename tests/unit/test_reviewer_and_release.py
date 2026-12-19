"""Unit tests for Stage 6 Reviewer and Stage 7 Release bundle + Eval report."""

from __future__ import annotations

import json
import time
from pathlib import Path

from aba.config import AppConfig
from aba.crew.build_crew import BuildCrew
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch, TokenBudget
from aba.llm.adapters import MockLLMAdapter
from aba.stages.architect import design_architecture
from aba.stages.integrator import integrate_app
from aba.stages.release import prepare_release
from aba.stages.requirements import analyze_requirements
from aba.stages.reviewer import review_generated_app
from aba.stages.verifier import run_verifier


def test_reviewer_and_release_bundle_created(
    tmp_path: Path, repo_root: Path, app_config: AppConfig
) -> None:
    req_text = (repo_root / "samples" / "room_booking.md").read_text(encoding="utf-8")
    adapter = MockLLMAdapter()
    budget = TokenBudget()
    started = time.monotonic()
    req = analyze_requirements(req_text, adapter=adapter, budget=budget)
    arch = design_architecture(req, adapter=adapter, budget=budget)

    ws = tmp_path / "ws_room"
    audit = AuditLogger(tmp_path / "audit.jsonl")
    BuildCrew(
        config=app_config,
        workspace_root=ws,
        adapter=adapter,
        budget=budget,
        kill_switch=KillSwitch(),
        audit=audit,
    ).run(run_id="r-room", arch=arch)
    integrate_app(run_id="r-room", arch=arch, workspace_root=ws, audit=audit)
    ver = run_verifier(run_id="r-room", arch=arch, workspace_root=ws, audit=audit)
    rev = review_generated_app(run_id="r-room", req=req, arch=arch, verification=ver, workspace_root=ws, audit=audit)
    assert rev.approved_for_release is True
    assert (ws / "review_report.md").exists()

    bundle = prepare_release(
        run_id="r-room",
        req=req,
        arch=arch,
        verification=ver,
        review=rev,
        budget=budget,
        repair_rounds=0,
        started_at=started,
        workspace_root=ws,
        audit=audit,
    )
    assert bundle.smoke_passed is True
    assert (ws / "RELEASE_NOTES.md").exists()
    assert (ws / "k8s" / "deployment.yaml").exists()
    assert (ws / "infra" / "terraform" / "main.tf").exists()
    ev = json.loads((ws / "eval_report.json").read_text(encoding="utf-8"))
    assert ev["build_success"] is True
    assert ev["auth_tests_passed"] == ev["auth_tests_total"]
    assert ev["audit_chain_valid"] is True
