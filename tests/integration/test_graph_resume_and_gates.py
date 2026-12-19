"""Integration tests for LangGraph orchestrator checkpoint resume and RBAC approval gates."""

from __future__ import annotations

from pathlib import Path

import pytest

from aba.auth.oidc import TestJWKSAuthority
from aba.auth.policy import AuthorizationError, AuthPolicyEngine
from aba.config import AppConfig
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch
from aba.graph.orchestrator import AppBuilderOrchestrator
from aba.llm.adapters import MockLLMAdapter
from aba.storage.db import RunDatabase


def test_langgraph_three_human_checkpoints_and_role_rejection(
    tmp_path: Path,
    repo_root: Path,
    app_config: AppConfig,
    jwks_authority: TestJWKSAuthority,
    policy_engine: AuthPolicyEngine,
) -> None:
    db = RunDatabase(f"sqlite:///{tmp_path / 'graph.db'}")
    audit = AuditLogger(tmp_path / "audit.jsonl")
    orch = AppBuilderOrchestrator(
        config=app_config,
        adapter=MockLLMAdapter(),
        policy_engine=policy_engine,
        db=db,
        audit=audit,
        kill_switch=KillSwitch(flag_file=tmp_path / ".kill"),
        workspaces_dir=tmp_path / "ws",
    )
    validator = jwks_authority.make_validator()
    requester = validator.validate(jwks_authority.issue_human_token(sub="alice", groups=["requester"]))
    architect = validator.validate(jwks_authority.issue_human_token(sub="bob", groups=["architect"]))
    rel_mgr = validator.validate(jwks_authority.issue_human_token(sub="carol", groups=["release-manager"]))

    req_text = (repo_root / "samples" / "todo_roles.md").read_text(encoding="utf-8")
    s1 = orch.start_run(run_id="r-lg-1", requirement=req_text, actor_claims=requester)
    assert s1["pending_checkpoint"] == "requirements"

    # Wrong role cannot approve architecture!
    s2 = orch.approve_and_resume(run_id="r-lg-1", checkpoint="requirements", decision="approve", claims=requester)
    assert s2["pending_checkpoint"] == "architecture"
    with pytest.raises(AuthorizationError):
        orch.approve_and_resume(run_id="r-lg-1", checkpoint="architecture", decision="approve", claims=requester)

    s3 = orch.approve_and_resume(run_id="r-lg-1", checkpoint="architecture", decision="approve", claims=architect)
    assert s3["pending_checkpoint"] == "release"
    assert s3["eval_report"]["build_success"] is True

    s4 = orch.approve_and_resume(run_id="r-lg-1", checkpoint="release", decision="approve", claims=rel_mgr)
    assert s4["status"] == "released"
    assert audit.verify_chain()["valid"] is True
