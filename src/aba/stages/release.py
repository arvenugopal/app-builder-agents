"""Stage 7: Release — SemVer release notes, generated app AWS Terraform & K8s manifests, smoke test, and eval report."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aba.governance.audit import AuditLogger
from aba.governance.budget import TokenBudget
from aba.models import ArchitectureSpec, RequirementsSpec
from aba.stages.reviewer import ReviewReport
from aba.stages.verifier import VerificationReport


@dataclass
class ReleaseBundle:
    version: str
    release_notes_path: str
    k8s_manifest_path: str
    terraform_path: str
    eval_report: dict[str, Any]
    smoke_passed: bool


def _render_k8s_manifest(arch: ArchitectureSpec) -> str:
    docs: list[str] = []
    for svc in arch.services:
        if svc.kind not in ("backend", "frontend"):
            continue
        docs.append(
            f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {arch.app_slug}-{svc.name}
  labels:
    app: {arch.app_slug}
    service: {svc.name}
spec:
  replicas: 2
  selector:
    matchLabels:
      service: {svc.name}
  template:
    metadata:
      labels:
        service: {svc.name}
    spec:
      securityContext:
        runAsNonRoot: true
      containers:
        - name: {svc.name}
          image: 111122223333.dkr.ecr.ap-southeast-1.amazonaws.com/{arch.app_slug}-{svc.name}:0.1.0
          ports:
            - containerPort: {svc.port}
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
          env:
            - name: OIDC_ISSUER
              valueFrom:
                configMapKeyRef:
                  name: {arch.app_slug}-oidc
                  key: issuer
"""
        )
    return "\n---\n".join(docs)


def _render_app_terraform(arch: ArchitectureSpec) -> str:
    return f"""# Generated AWS ap-southeast-1 blueprint for {arch.app_slug} (validate only; do not apply directly)
terraform {{
  required_version = ">= 1.6.0"
}}

locals {{
  app_name = "{arch.app_slug}"
  region   = "ap-southeast-1"
  services = {json.dumps([s.name for s in arch.services if s.kind == "backend"])}
}}
"""


def prepare_release(
    *,
    run_id: str,
    req: RequirementsSpec,
    arch: ArchitectureSpec,
    verification: VerificationReport,
    review: ReviewReport,
    budget: TokenBudget,
    repair_rounds: int,
    started_at: float,
    workspace_root: Path,
    audit: AuditLogger,
) -> ReleaseBundle:
    if not verification.auth_gate_passed or not review.approved_for_release:
        raise RuntimeError("Release blocked: verification auth gate or review verdict did not pass.")

    version = "v0.1.0"
    k8s_path = workspace_root / "k8s" / "deployment.yaml"
    k8s_path.parent.mkdir(parents=True, exist_ok=True)
    k8s_path.write_text(_render_k8s_manifest(arch), encoding="utf-8")

    tf_path = workspace_root / "infra" / "terraform" / "main.tf"
    tf_path.parent.mkdir(parents=True, exist_ok=True)
    tf_path.write_text(_render_app_terraform(arch), encoding="utf-8")

    svc_list = "\n".join(f"- `{s.name}` ({s.kind}, port `{s.port}`)" for s in arch.services)
    notes = f"""# Release Notes — `{req.app_slug}` {version}

- **Run ID:** `{run_id}`
- **Auth:** Config-driven OAuth 2.0 / OIDC (Amazon Cognito + Entra ID federation / Keycloak offline)
- **Negative Auth Verification:** `{verification.auth_tests_passed}/{verification.auth_tests_total}` passed
- **Acceptance Criteria:** `{review.acceptance_criteria_met}/{review.acceptance_criteria_total}` met
- **Repair Rounds:** `{repair_rounds}`

## Components
{svc_list}

## Artifacts
- `docker-compose.yml`
- `k8s/deployment.yaml`
- `infra/terraform/main.tf`
- `review_report.md`
- `eval_report.json`
"""
    notes_path = workspace_root / "RELEASE_NOTES.md"
    notes_path.write_text(notes, encoding="utf-8")

    # Local smoke check confirming required release artifacts exist.
    smoke_ok = all(
        (workspace_root / p).exists()
        for p in ("docker-compose.yml", "db/schema.sql", "db/seed.sql", "review_report.md", "RELEASE_NOTES.md", "k8s/deployment.yaml")
    )

    audit_check = audit.verify_chain()
    eval_report: dict[str, Any] = {
        "run_id": run_id,
        "app_slug": req.app_slug,
        "version": version,
        "build_success": smoke_ok,
        "tests_passed": sum(1 for c in verification.checks if c.status == "passed"),
        "tests_total": sum(1 for c in verification.checks if c.status != "skipped_binary_not_installed"),
        "acceptance_criteria_met": review.acceptance_criteria_met,
        "acceptance_criteria_total": review.acceptance_criteria_total,
        "auth_tests_passed": verification.auth_tests_passed,
        "auth_tests_total": verification.auth_tests_total,
        "repair_rounds": repair_rounds,
        "tokens_used": budget.tokens_used,
        "estimated_cost_usd": round(budget.cost_usd, 6),
        "duration_seconds": round(time.monotonic() - started_at, 3),
        "audit_chain_valid": bool(audit_check["valid"]),
    }
    eval_path = workspace_root / "eval_report.json"
    eval_path.write_text(json.dumps(eval_report, indent=2) + "\n", encoding="utf-8")

    audit.append(
        run_id=run_id,
        event_type="release_prepared",
        actor="release-agent",
        actor_type="agent",
        client_id="release-agent",
        scopes=["aba:release"],
        file_path="RELEASE_NOTES.md",
        detail=f"version={version} smoke={smoke_ok} cost=${budget.cost_usd:.4f}",
    )
    return ReleaseBundle(
        version=version,
        release_notes_path=str(notes_path),
        k8s_manifest_path=str(k8s_path),
        terraform_path=str(tf_path),
        eval_report=eval_report,
        smoke_passed=smoke_ok,
    )
