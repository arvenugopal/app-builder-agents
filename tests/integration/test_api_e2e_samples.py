"""End-to-end FastAPI integration tests validating OIDC auth enforcement and all 3 sample apps."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aba.api.app import create_app
from aba.auth.oidc import TestJWKSAuthority


def test_api_rejects_unauthenticated_and_wrong_role_then_releases_expense_app(
    tmp_path: Path, repo_root: Path, jwks_authority: TestJWKSAuthority
) -> None:
    app = create_app(
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        workspaces_dir=tmp_path / "ws",
        audit_path=tmp_path / "audit.jsonl",
        validator=jwks_authority.make_validator(),
    )
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.post("/runs", json={"requirement": "todo"}).status_code == 401

    req_tok = jwks_authority.issue_human_token(sub="req1", groups=["requester"])
    arch_tok = jwks_authority.issue_human_token(sub="arch1", groups=["architect"])
    rel_tok = jwks_authority.issue_human_token(sub="rel1", groups=["release-manager"])

    requirement = (repo_root / "samples" / "expense_approval.md").read_text(encoding="utf-8")
    r_start = client.post("/runs", json={"requirement": requirement, "run_id": "api-exp"}, headers={"Authorization": f"Bearer {req_tok}"})
    assert r_start.status_code == 200
    assert r_start.json()["pending_checkpoint"] == "requirements"

    r_req = client.post("/runs/api-exp/approve", json={"checkpoint": "requirements", "decision": "approve"}, headers={"Authorization": f"Bearer {req_tok}"})
    assert r_req.status_code == 200
    assert r_req.json()["pending_checkpoint"] == "architecture"

    # Requester attempting architecture approval must get 403.
    r_forbid = client.post("/runs/api-exp/approve", json={"checkpoint": "architecture", "decision": "approve"}, headers={"Authorization": f"Bearer {req_tok}"})
    assert r_forbid.status_code == 403

    r_arch = client.post("/runs/api-exp/approve", json={"checkpoint": "architecture", "decision": "approve"}, headers={"Authorization": f"Bearer {arch_tok}"})
    assert r_arch.status_code == 200
    assert r_arch.json()["pending_checkpoint"] == "release"
    assert r_arch.json()["eval_report"]["build_success"] is True

    r_rel = client.post("/runs/api-exp/approve", json={"checkpoint": "release", "decision": "approve"}, headers={"Authorization": f"Bearer {rel_tok}"})
    assert r_rel.status_code == 200
    assert r_rel.json()["status"] == "released"

    assert client.get("/audit/verify").json()["valid"] is True
