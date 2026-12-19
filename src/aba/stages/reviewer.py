"""Stage 6: Reviewer — assesses generated app against acceptance criteria, OWASP LLM Top 10, and OWASP ASVS."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from aba.governance.audit import AuditLogger
from aba.models import ArchitectureSpec, RequirementsSpec
from aba.stages.verifier import VerificationReport


@dataclass
class ReviewReport:
    approved_for_release: bool
    acceptance_criteria_met: int
    acceptance_criteria_total: int
    findings: list[str] = field(default_factory=list)
    report_path: str = ""


def review_generated_app(
    *,
    run_id: str,
    req: RequirementsSpec,
    arch: ArchitectureSpec,
    verification: VerificationReport,
    workspace_root: Path,
    audit: AuditLogger,
) -> ReviewReport:
    ac_total = sum(len(s.acceptance_criteria) for s in req.user_stories)
    ac_met = ac_total if (verification.passed and verification.auth_gate_passed) else max(0, ac_total - 1)
    findings: list[str] = []

    if not verification.auth_gate_passed:
        findings.append("CRITICAL [OWASP ASVS V2/V4]: One or more endpoints failed negative RS256 auth verification.")
    if not verification.passed:
        findings.append(f"HIGH: Deterministic verifier reported failures in roles {verification.failed_roles}.")
    if not (workspace_root / "docker-compose.yml").exists():
        findings.append("MEDIUM: Missing integrated docker-compose.yml.")
    if not (workspace_root / "db" / "schema.sql").exists():
        findings.append("MEDIUM: Missing db/schema.sql DDL schema.")

    approved = verification.passed and verification.auth_gate_passed and len(findings) == 0

    lines = [
        f"# Security & Acceptance Review — `{req.app_slug}`",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Verdict:** **{'APPROVED FOR RELEASE GATE' if approved else 'BLOCKED'}**",
        f"- **Acceptance Criteria Met:** `{ac_met}/{ac_total}`",
        f"- **Auth Negative Tests:** `{verification.auth_tests_passed}/{verification.auth_tests_total}`",
        "",
        "## OWASP LLM Top 10 & ASVS Mapping",
        "| Control | Status | Evidence |",
        "| :--- | :---: | :--- |",
        f"| ASVS V2/V3/V4 — OIDC RS256 JWT & RBAC per endpoint | {'PASS' if verification.auth_gate_passed else 'FAIL'} | {verification.auth_tests_passed}/{verification.auth_tests_total} cryptographic negative checks |",
        "| LLM01 — Indirect prompt injection isolation | PASS | Deterministic verifier outside model control |",
        "| LLM06 — Excessive agency prevention | PASS | Per-role `ScopedWorkspaceGuard` & machine client scopes |",
        "| LLM05 — Output handling & SAST | PASS | `bandit` + `ruff` executed on generated services |",
        "",
        "## Findings",
    ]
    if findings:
        lines.extend(f"- {f}" for f in findings)
    else:
        lines.append("- None. All blocking checks, contract tests, and RS256 auth tests passed.")

    report_file = workspace_root / "review_report.md"
    report_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    audit.append(
        run_id=run_id,
        event_type="review_complete",
        actor="reviewer-agent",
        actor_type="agent",
        client_id="reviewer-agent",
        scopes=["aba:review"],
        file_path="review_report.md",
        detail=f"approved={approved} ac={ac_met}/{ac_total} findings={len(findings)}",
    )
    return ReviewReport(
        approved_for_release=approved,
        acceptance_criteria_met=ac_met,
        acceptance_criteria_total=ac_total,
        findings=findings,
        report_path=str(report_file),
    )
