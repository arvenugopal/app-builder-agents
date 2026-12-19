"""FastAPI orchestrator API with OIDC JWT validation, RBAC approvals, kill switch, and audit verification."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from aba.auth.oidc import OIDCJWTValidator, TestJWKSAuthority
from aba.auth.policy import AuthorizationError, AuthPolicyEngine
from aba.config import load_app_config, load_env_settings
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch
from aba.graph.orchestrator import AppBuilderOrchestrator
from aba.llm.adapters import build_model_adapter
from aba.models import CheckpointName, TokenClaims
from aba.storage.db import RunDatabase

bearer = HTTPBearer(auto_error=False)


class SubmitRunRequest(BaseModel):
    requirement: str
    run_id: str | None = None


class ApproveRequest(BaseModel):
    checkpoint: CheckpointName
    decision: str = "approve"
    comment: str = ""


def create_app(
    *,
    database_url: str | None = None,
    workspaces_dir: Path | None = None,
    audit_path: Path | None = None,
    validator: OIDCJWTValidator | None = None,
) -> FastAPI:
    cfg = load_app_config()
    env = load_env_settings()
    ws_dir = Path(workspaces_dir or env.workspaces_dir)
    ws_dir.mkdir(parents=True, exist_ok=True)
    db = RunDatabase(database_url or env.database_url)
    audit = AuditLogger(audit_path or (ws_dir / "audit_chain.jsonl"))
    kill_switch = KillSwitch(flag_file=ws_dir / ".kill_switch", env_tripped=env.kill_switch)
    policy = AuthPolicyEngine(
        cfg.auth_policy,
        max_machine_ttl_seconds=cfg.oidc.max_machine_token_ttl_seconds,
    )
    adapter = build_model_adapter(
        env.llm_provider or cfg.llm.default_provider,
        bedrock_region=cfg.llm.bedrock_region,
        bedrock_model_id=cfg.llm.bedrock_model_id,
    )
    orch = AppBuilderOrchestrator(
        config=cfg,
        adapter=adapter,
        policy_engine=policy,
        db=db,
        audit=audit,
        kill_switch=kill_switch,
        workspaces_dir=ws_dir,
    )
    if validator is None:
        validator = OIDCJWTValidator(
            issuer=env.oidc_issuer or cfg.oidc.issuer,
            audience=env.oidc_audience or cfg.oidc.audience,
            jwks_url=env.oidc_jwks_url or cfg.oidc.jwks_url,
        )

    app = FastAPI(
        title="App Builder Agents Orchestrator API",
        version="0.1.0",
        description="Governed, OIDC-secured multi-agent app builder reference build.",
    )
    app.state.orchestrator = orch
    app.state.db = db
    app.state.audit = audit
    app.state.kill_switch = kill_switch
    app.state.validator = validator

    def _auth_claims(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> TokenClaims:
        if creds is None or not creds.credentials:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
        try:
            claims: TokenClaims = app.state.validator.validate(creds.credentials)
            return claims
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid JWT: {exc}") from exc

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "llm_provider": env.llm_provider or cfg.llm.default_provider}

    @app.post("/runs")
    def submit_run(req: SubmitRunRequest, claims: TokenClaims = Depends(_auth_claims)) -> dict[str, Any]:
        run_id = req.run_id or f"run-{uuid4().hex[:8]}"
        state = orch.start_run(run_id=run_id, requirement=req.requirement, actor_claims=claims)
        return {
            "run_id": run_id,
            "stage": state.get("stage"),
            "status": state.get("status"),
            "pending_checkpoint": state.get("pending_checkpoint"),
        }

    @app.get("/runs")
    def list_runs() -> dict[str, Any]:
        runs = db.list_runs()
        return {"count": len(runs), "runs": runs}

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        data = db.get_run(run_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return data

    @app.post("/runs/{run_id}/approve")
    def approve_run(run_id: str, req: ApproveRequest, claims: TokenClaims = Depends(_auth_claims)) -> dict[str, Any]:
        try:
            state = orch.approve_and_resume(
                run_id=run_id,
                checkpoint=req.checkpoint,
                decision=req.decision,
                claims=claims,
                comment=req.comment,
            )
        except AuthorizationError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        return {
            "run_id": run_id,
            "stage": state.get("stage"),
            "status": state.get("status"),
            "pending_checkpoint": state.get("pending_checkpoint"),
            "eval_report": state.get("eval_report"),
        }

    @app.post("/runs/{run_id}/kill")
    def kill_run(run_id: str, claims: TokenClaims = Depends(_auth_claims)) -> dict[str, str]:
        if "admin" not in claims.groups and "release-manager" not in claims.groups:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requires admin or release-manager role")
        kill_switch.trip_run(run_id)
        audit.append(
            run_id=run_id,
            event_type="kill_switch_tripped",
            actor=claims.sub,
            actor_type="human",
            detail=f"Kill switch activated for {run_id}",
        )
        return {"run_id": run_id, "status": "killed"}

    @app.get("/audit")
    def list_audit(run_id: str | None = None) -> dict[str, Any]:
        entries = audit.entries(run_id=run_id)
        return {"count": len(entries), "entries": [e.model_dump(mode="json") for e in entries]}

    @app.get("/audit/verify")
    def verify_audit() -> dict[str, Any]:
        return audit.verify_chain()

    return app


app = create_app(validator=TestJWKSAuthority().make_validator())
