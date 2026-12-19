"""Unit tests for Stage 3 CrewAI 5-agent build crew and Stage 4 Integrator."""

from __future__ import annotations

from pathlib import Path

from aba.auth.oidc import TestJWKSAuthority
from aba.auth.policy import AuthPolicyEngine
from aba.config import AppConfig
from aba.crew.build_crew import CREW_SCOPE_MAP, BuildCrew
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch, TokenBudget
from aba.llm.adapters import MockLLMAdapter
from aba.stages.architect import design_architecture
from aba.stages.integrator import integrate_app
from aba.stages.requirements import analyze_requirements


def test_build_crew_and_integrator_generate_all_layers(
    tmp_path: Path,
    repo_root: Path,
    app_config: AppConfig,
    jwks_authority: TestJWKSAuthority,
    policy_engine: AuthPolicyEngine,
) -> None:
    req_text = (repo_root / "samples" / "expense_approval.md").read_text(encoding="utf-8")
    budget = TokenBudget()
    adapter = MockLLMAdapter()
    req = analyze_requirements(req_text, adapter=adapter, budget=budget)
    arch = design_architecture(req, adapter=adapter, budget=budget)

    ws = tmp_path / "ws"
    audit = AuditLogger(tmp_path / "audit.jsonl")
    validator = jwks_authority.make_validator()
    machine_tokens = {
        role: validator.validate(
            jwks_authority.issue_machine_token(client_id=f"{role}-agent", scopes=[scope], ttl_seconds=600)
        )
        for role, scope in CREW_SCOPE_MAP.items()
    }

    crew = BuildCrew(
        config=app_config,
        workspace_root=ws,
        adapter=adapter,
        budget=budget,
        kill_switch=KillSwitch(),
        audit=audit,
        policy_engine=policy_engine,
    )
    res = crew.run(run_id="r-exp", arch=arch, machine_tokens=machine_tokens)
    assert set(res.roles_executed) == set(CREW_SCOPE_MAP.keys())
    assert (ws / "frontend" / "lib" / "oidc.ts").exists()
    assert (ws / "services" / "expenses-api" / "app" / "main.py").exists()
    assert (ws / "services" / "approvals-api" / "app" / "auth.py").exists()
    assert (ws / "db" / "schema.sql").exists()
    assert (ws / "tests" / "test_generated_services.py").exists()
    assert (ws / "infra" / "openapi" / "expenses-api.json").exists()

    integrated = integrate_app(run_id="r-exp", arch=arch, workspace_root=ws, audit=audit)
    assert "docker-compose.yml" in integrated
    assert (ws / "db" / "seed.sql").exists()
    assert (ws / "tests" / "test_contracts.py").exists()
    assert audit.verify_chain()["valid"] is True
