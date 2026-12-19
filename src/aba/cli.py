"""CLI entry point for App Builder Agents (aba)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aba.auth.oidc import TestJWKSAuthority, request_device_code
from aba.auth.policy import AuthPolicyEngine
from aba.config import load_app_config
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch
from aba.graph.orchestrator import AppBuilderOrchestrator
from aba.llm.adapters import build_model_adapter
from aba.storage.db import RunDatabase


def _cmd_demo(args: argparse.Namespace) -> int:
    cfg = load_app_config()
    sample_path = cfg.repo_root / "samples" / f"{args.sample}.md"
    requirement = sample_path.read_text(encoding="utf-8")

    ws_dir = Path(args.workspaces_dir)
    ws_dir.mkdir(parents=True, exist_ok=True)
    db = RunDatabase(args.db)
    audit = AuditLogger(ws_dir / "audit_chain.jsonl")
    ks = KillSwitch(flag_file=ws_dir / ".kill_switch")
    policy = AuthPolicyEngine(cfg.auth_policy, max_machine_ttl_seconds=cfg.oidc.max_machine_token_ttl_seconds)
    adapter = build_model_adapter(args.provider, bedrock_region=cfg.llm.bedrock_region, bedrock_model_id=cfg.llm.bedrock_model_id)
    orch = AppBuilderOrchestrator(
        config=cfg,
        adapter=adapter,
        policy_engine=policy,
        db=db,
        audit=audit,
        kill_switch=ks,
        workspaces_dir=ws_dir,
    )

    auth = TestJWKSAuthority(issuer=cfg.oidc.issuer, audience=cfg.oidc.audience)
    validator = auth.make_validator()
    req_claims = validator.validate(auth.issue_human_token(sub="demo.requester", groups=["requester"]))
    arch_claims = validator.validate(auth.issue_human_token(sub="demo.architect", groups=["architect"]))
    rel_claims = validator.validate(auth.issue_human_token(sub="demo.release", groups=["release-manager"]))

    run_id = f"demo-{args.sample}"
    orch.start_run(run_id=run_id, requirement=requirement, actor_claims=req_claims)
    orch.approve_and_resume(run_id=run_id, checkpoint="requirements", decision="approve", claims=req_claims, comment="Scope verified.")
    orch.approve_and_resume(run_id=run_id, checkpoint="architecture", decision="approve", claims=arch_claims, comment="OpenAPI & OIDC matrix approved.")
    final = orch.approve_and_resume(run_id=run_id, checkpoint="release", decision="approve", claims=rel_claims, comment="Release approved.")

    print(json.dumps({"run_id": run_id, "status": final.get("status"), "eval_report": final.get("eval_report")}, indent=2))
    return 0 if final.get("status") == "released" and bool((final.get("eval_report") or {}).get("build_success")) else 1


def _cmd_login(args: argparse.Namespace) -> int:
    cfg = load_app_config()
    data = request_device_code(cfg.oidc.device_auth_endpoint, cfg.oidc.cli_client_id)
    print(json.dumps(data, indent=2))
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="aba", description="App Builder Agents CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Run an offline end-to-end sample build with RBAC approvals")
    p_demo.add_argument("--sample", default="todo_roles", choices=["todo_roles", "expense_approval", "room_booking"])
    p_demo.add_argument("--provider", default="mock", choices=["mock", "bedrock", "anthropic", "openai"])
    p_demo.add_argument("--db", default="sqlite:///./aba_local.db")
    p_demo.add_argument("--workspaces-dir", default="./workspaces")
    p_demo.set_defaults(func=_cmd_demo)

    p_login = sub.add_parser("login", help="Start OAuth 2.0 Device Code flow login")
    p_login.set_defaults(func=_cmd_login)

    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main(sys.argv[1:])
