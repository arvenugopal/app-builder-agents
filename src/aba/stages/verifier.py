"""Stage 5: Deterministic Verifier (outside model control) with RS256 negative auth tests and CrewAI failure routing."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from aba.auth.oidc import TestJWKSAuthority
from aba.governance.audit import AuditLogger
from aba.models import ArchitectureSpec, CrewRole


@dataclass
class CheckResult:
    name: str
    status: str  # "passed" | "failed" | "skipped_binary_not_installed"
    owner_role: CrewRole
    detail: str = ""


@dataclass
class VerificationReport:
    passed: bool
    auth_gate_passed: bool
    auth_tests_passed: int
    auth_tests_total: int
    checks: list[CheckResult] = field(default_factory=list)
    failed_roles: list[CrewRole] = field(default_factory=list)


def _load_generated_app(workspace_root: Path, svc_name: str) -> Any:
    pkg = f"verify_{abs(hash(str(workspace_root)))}_{svc_name.replace('-', '_')}"
    svc_dir = workspace_root / "services" / svc_name / "app"
    spec_i = importlib.util.spec_from_file_location(pkg, svc_dir / "__init__.py", submodule_search_locations=[str(svc_dir)])
    assert spec_i and spec_i.loader
    mod_i = importlib.util.module_from_spec(spec_i)
    sys.modules[pkg] = mod_i
    spec_i.loader.exec_module(mod_i)
    spec_m = importlib.util.spec_from_file_location(f"{pkg}.main", svc_dir / "main.py")
    assert spec_m and spec_m.loader
    mod_m = importlib.util.module_from_spec(spec_m)
    sys.modules[f"{pkg}.main"] = mod_m
    spec_m.loader.exec_module(mod_m)
    return mod_m.app


def _run_auth_negative_tests(workspace_root: Path, arch: ArchitectureSpec) -> tuple[bool, int, int, list[str]]:
    auth = TestJWKSAuthority()
    prev_iss = os.environ.get("OIDC_ISSUER")
    prev_aud = os.environ.get("OIDC_AUDIENCE")
    os.environ["OIDC_ISSUER"] = auth.issuer
    os.environ["OIDC_AUDIENCE"] = auth.audience
    passed = 0
    total = 0
    failures: list[str] = []

    try:
        all_roles = {r for rule in arch.auth_matrix for r in rule.allowed_roles}
        loaded_apps: dict[str, Any] = {}
        for svc in arch.services:
            if svc.kind == "backend":
                app = _load_generated_app(workspace_root, svc.name)
                app.state.jwks_override = auth.jwks
                loaded_apps[svc.name] = TestClient(app)

        for rule in arch.auth_matrix:
            client = loaded_apps[rule.service]
            path = rule.path.replace("{item_id}", "item-1")

            # 1. Missing token -> 401
            total += 1
            r_miss = client.request(rule.method, path)
            if r_miss.status_code == 401:
                passed += 1
            else:
                failures.append(f"{rule.service} {rule.method} {path}: missing token returned {r_miss.status_code}")

            # 2. Expired token -> 401
            total += 1
            exp_tok = auth.issue_human_token(sub="u", groups=rule.allowed_roles, scopes=[rule.required_scope], ttl_seconds=-30)
            r_exp = client.request(rule.method, path, headers={"Authorization": f"Bearer {exp_tok}"})
            if r_exp.status_code == 401:
                passed += 1
            else:
                failures.append(f"{rule.service} {rule.method} {path}: expired token returned {r_exp.status_code}")

            # 3. Tampered signature -> 401
            total += 1
            good_tok = auth.issue_human_token(sub="u", groups=rule.allowed_roles, scopes=[rule.required_scope])
            parts = good_tok.split(".")
            tampered = f"{parts[0]}.{parts[1]}.{'X' * len(parts[2])}"
            r_tamp = client.request(rule.method, path, headers={"Authorization": f"Bearer {tampered}"})
            if r_tamp.status_code == 401:
                passed += 1
            else:
                failures.append(f"{rule.service} {rule.method} {path}: tampered token returned {r_tamp.status_code}")

            # 4. Wrong role -> 403
            wrong_roles = sorted(all_roles - set(rule.allowed_roles))
            if wrong_roles:
                total += 1
                wr_tok = auth.issue_human_token(sub="u", groups=[wrong_roles[0]], scopes=[rule.required_scope])
                r_wr = client.request(rule.method, path, headers={"Authorization": f"Bearer {wr_tok}"})
                if r_wr.status_code == 403:
                    passed += 1
                else:
                    failures.append(f"{rule.service} {rule.method} {path}: wrong role returned {r_wr.status_code}")

            # 5. Missing scope -> 403
            total += 1
            ns_tok = auth.issue_human_token(sub="u", groups=rule.allowed_roles, scopes=["openid"])
            r_ns = client.request(rule.method, path, headers={"Authorization": f"Bearer {ns_tok}"})
            if r_ns.status_code == 403:
                passed += 1
            else:
                failures.append(f"{rule.service} {rule.method} {path}: missing scope returned {r_ns.status_code}")

            # 6. Valid role + scope -> 200
            total += 1
            r_ok = client.request(rule.method, path, headers={"Authorization": f"Bearer {good_tok}"})
            if r_ok.status_code == 200:
                passed += 1
            else:
                failures.append(f"{rule.service} {rule.method} {path}: valid token returned {r_ok.status_code}")
    finally:
        if prev_iss is None:
            os.environ.pop("OIDC_ISSUER", None)
        else:
            os.environ["OIDC_ISSUER"] = prev_iss
        if prev_aud is None:
            os.environ.pop("OIDC_AUDIENCE", None)
        else:
            os.environ["OIDC_AUDIENCE"] = prev_aud

    return (len(failures) == 0), passed, total, failures


def _run_tool(name: str, args: list[str], cwd: Path, owner: CrewRole) -> CheckResult:
    if shutil.which(args[0]) is None:
        return CheckResult(name=name, status="skipped_binary_not_installed", owner_role=owner, detail=f"{args[0]} not on PATH")
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
    if proc.returncode == 0:
        return CheckResult(name=name, status="passed", owner_role=owner, detail="clean")
    return CheckResult(name=name, status="failed", owner_role=owner, detail=(proc.stdout + proc.stderr)[:600])


def run_verifier(
    *,
    run_id: str,
    arch: ArchitectureSpec,
    workspace_root: Path,
    audit: AuditLogger,
) -> VerificationReport:
    checks: list[CheckResult] = []
    py_bin = sys.executable
    ruff_bin = str(Path(py_bin).parent / "ruff")
    bandit_bin = str(Path(py_bin).parent / "bandit")
    mypy_bin = str(Path(py_bin).parent / "mypy")

    # 1. Ruff on generated services
    checks.append(_run_tool("ruff", [ruff_bin if Path(ruff_bin).exists() else "ruff", "check", "--ignore", "E501,B008,S101", "services"], workspace_root, "backend_developer"))
    # 2. Bandit on generated services
    checks.append(_run_tool("bandit", [bandit_bin if Path(bandit_bin).exists() else "bandit", "-r", "services", "-ll", "-q"], workspace_root, "backend_developer"))
    # 3. Mypy independently per microservice directory
    mypy_exe = mypy_bin if Path(mypy_bin).exists() else "mypy"
    app_dirs = sorted((workspace_root / "services").glob("*/app"))
    if shutil.which(mypy_exe) is None:
        checks.append(CheckResult(name="mypy", status="skipped_binary_not_installed", owner_role="backend_developer", detail="mypy not on PATH"))
    else:
        mypy_errs: list[str] = []
        for ad in app_dirs:
            proc = subprocess.run([mypy_exe, "--ignore-missing-imports", "app"], cwd=ad.parent, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
            if proc.returncode != 0:
                mypy_errs.append(f"{ad.parent.name}: {(proc.stdout + proc.stderr)[:250]}")
        checks.append(
            CheckResult(
                name="mypy",
                status="passed" if not mypy_errs else "failed",
                owner_role="backend_developer",
                detail="clean" if not mypy_errs else " | ".join(mypy_errs),
            )
        )
    # 4. Pytest on generated tests
    checks.append(_run_tool("pytest", [py_bin, "-m", "pytest", "-q", "tests"], workspace_root, "test_engineer"))
    # 5. Contract check against OpenAPI specs
    contract_failures: list[str] = []
    for spec_file in sorted((workspace_root / "infra" / "openapi").glob("*.json")):
        svc_name = spec_file.stem
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        app = _load_generated_app(workspace_root, svc_name)
        live_paths = {getattr(r, "path", "") for r in app.routes}
        for p in spec["paths"]:
            if p not in live_paths:
                contract_failures.append(f"{svc_name} missing {p}")
    checks.append(
        CheckResult(
            name="contract_tests",
            status="passed" if not contract_failures else "failed",
            owner_role="backend_developer",
            detail="; ".join(contract_failures) if contract_failures else "all OpenAPI paths match",
        )
    )
    # 6. Cryptographic RS256 negative auth tests (release blocker!)
    auth_ok, auth_passed, auth_total, auth_fails = _run_auth_negative_tests(workspace_root, arch)
    checks.append(
        CheckResult(
            name="auth_negative_tests",
            status="passed" if auth_ok else "failed",
            owner_role="backend_developer",
            detail=f"{auth_passed}/{auth_total} passed" + (f" | {'; '.join(auth_fails[:3])}" if auth_fails else ""),
        )
    )
    # 7. Optional external scanners (reported honestly if absent)
    checks.append(_run_tool("eslint", ["eslint", "frontend"], workspace_root, "frontend_developer"))
    checks.append(_run_tool("gitleaks", ["gitleaks", "detect", "--no-git", "--source", "."], workspace_root, "devops_engineer"))
    checks.append(_run_tool("trivy", ["trivy", "fs", "--quiet", "."], workspace_root, "devops_engineer"))

    failed_roles: list[CrewRole] = []
    overall_ok = True
    for c in checks:
        if c.status == "failed":
            overall_ok = False
            if c.owner_role not in failed_roles:
                failed_roles.append(c.owner_role)

    audit.append(
        run_id=run_id,
        event_type="verify_complete",
        actor="verifier-agent",
        actor_type="agent",
        client_id="verifier-agent",
        scopes=["aba:verify"],
        detail=f"passed={overall_ok} auth={auth_passed}/{auth_total} failed_roles={failed_roles}",
    )
    return VerificationReport(
        passed=overall_ok and auth_ok,
        auth_gate_passed=auth_ok,
        auth_tests_passed=auth_passed,
        auth_tests_total=auth_total,
        checks=checks,
        failed_roles=failed_roles,
    )
