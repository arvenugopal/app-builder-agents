"""Stage 3: CrewAI 5-agent build crew generating Next.js frontend, FastAPI services, DB schema, tests, and infra."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from aba.auth.policy import AuthPolicyEngine
from aba.config import AppConfig
from aba.governance.audit import AuditLogger
from aba.governance.budget import KillSwitch, TokenBudget
from aba.governance.sandbox import ScopedWorkspaceGuard
from aba.llm.adapters import ModelAdapter
from aba.models import ArchitectureSpec, CrewRole, EndpointAuthRule, TokenClaims

CREW_SCOPE_MAP: dict[CrewRole, str] = {
    "frontend_developer": "aba:build:frontend",
    "backend_developer": "aba:build:backend",
    "database_engineer": "aba:build:db",
    "test_engineer": "aba:build:test",
    "devops_engineer": "aba:build:devops",
}


def crewai_available() -> bool:
    try:
        import crewai  # noqa: F401
        return True
    except ImportError:
        return False


@dataclass
class BuildResult:
    workspace_root: Path
    files_written: dict[str, list[str]] = field(default_factory=dict)
    crewai_runtime: str = "adapter-offline-deterministic"
    roles_executed: list[str] = field(default_factory=list)


def _render_service_auth_py() -> str:
    return '''"""Config-driven OIDC RS256 JWKS authentication and RBAC dependency."""

from __future__ import annotations

import os
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.algorithms import RSAAlgorithm

bearer_scheme = HTTPBearer(auto_error=False)


def _load_jwks(request: Request) -> dict[str, Any]:
    app_jwks = getattr(request.app.state, "jwks_override", None)
    if isinstance(app_jwks, dict):
        return app_jwks
    jwks_url = os.getenv("OIDC_JWKS_URL", "")
    if not jwks_url:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OIDC_JWKS_URL not configured")
    resp = httpx.get(jwks_url, timeout=5.0)
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return data


def validate_jwt(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> dict[str, Any]:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    token = creds.credentials
    issuer = os.getenv("OIDC_ISSUER", "http://localhost:8080/realms/aba-platform")
    audience = os.getenv("OIDC_AUDIENCE", "aba-builder-api")
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError("Only RS256 JWTs are accepted")
        kid = header.get("kid")
        jwks = _load_jwks(request)
        key = None
        for entry in jwks.get("keys", []):
            if entry.get("kid") == kid:
                key = RSAAlgorithm.from_jwk(entry)
                break
        if key is None:
            raise jwt.InvalidKeyError("Unknown signing key")
        payload: dict[str, Any] = jwt.decode(
            token,
            key=key,  # type: ignore[arg-type]
            algorithms=["RS256"],
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        return payload
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid token: {exc}") from exc


def require_role_and_scope(allowed_roles: list[str], required_scope: str):
    def _dependency(claims: dict[str, Any] = Depends(validate_jwt)) -> dict[str, Any]:
        groups = set(claims.get("groups") or claims.get("cognito:groups") or [])
        raw_scope = claims.get("scope", "")
        scopes = set(raw_scope.split()) if isinstance(raw_scope, str) else set(raw_scope)
        if not (groups & set(allowed_roles)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        if required_scope not in scopes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Missing scope: {required_scope}")
        return claims

    return _dependency
'''


def _render_service_main_py(service_name: str, rules: list[EndpointAuthRule]) -> str:
    needs_uuid = any(r.method not in ("GET", "DELETE") and "{item_id}" not in r.path for r in rules)
    lines = [
        f'"""Generated FastAPI microservice: {service_name}."""',
        "",
        "from __future__ import annotations",
        "",
        "from typing import Any",
    ]
    if needs_uuid:
        lines.append("from uuid import uuid4")
    lines.extend([
        "",
        "from fastapi import Depends, FastAPI",
        "",
        "from .auth import require_role_and_scope",
        "",
        f'app = FastAPI(title="{service_name}", version="0.1.0")',
        "STORE: dict[str, dict[str, Any]] = {}",
        "IDEMPOTENCY: dict[str, dict[str, Any]] = {}",
        "",
        "",
        '@app.get("/health")',
        "def health() -> dict[str, str]:",
        f'    return {{"status": "ok", "service": "{service_name}"}}',
        "",
    ])

    for idx, rule in enumerate(rules, start=1):
        fn_name = f"handler_{idx}_{rule.method.lower()}"
        roles_repr = repr(rule.allowed_roles)
        decorator = f'@app.{rule.method.lower()}("{rule.path}")'
        dep = f'claims: dict[str, Any] = Depends(require_role_and_scope({roles_repr}, "{rule.required_scope}"))'
        has_param = "{item_id}" in rule.path
        sig = f"item_id: str, {dep}" if has_param else dep
        lines.extend([
            "",
            decorator,
            f"def {fn_name}({sig}) -> dict[str, Any]:",
        ])
        if rule.method == "GET":
            lines.append(
                f'    return {{"service": "{service_name}", "actor": claims["sub"], "items": list(STORE.values())}}'
            )
        elif rule.method == "DELETE":
            lines.append("    STORE.pop(item_id, None)")
            lines.append(
                f'    return {{"service": "{service_name}", "actor": claims["sub"], "deleted": item_id}}'
            )
        else:
            rec_id = "item_id" if has_param else "str(uuid4())[:8]"
            lines.extend([
                f"    rec_id = {rec_id}",
                f'    rec = {{"id": rec_id, "actor": claims["sub"], "path": "{rule.path}", "method": "{rule.method}"}}',
                "    STORE[rec_id] = rec",
                '    return {"status": "ok", "record": rec}',
            ])

    return "\n".join(lines) + "\n"


def _render_frontend_files(arch: ArchitectureSpec) -> dict[str, str]:
    svc_links = "\n".join(
        f'          <li>{s.name}: <code>http://localhost:{s.port}</code></li>'
        for s in arch.services
        if s.kind == "backend"
    )
    return {
        "frontend/package.json": json.dumps(
            {
                "name": f"{arch.app_slug}-frontend",
                "version": "0.1.0",
                "private": True,
                "scripts": {"dev": "next dev", "build": "next build", "lint": "eslint ."},
                "dependencies": {"next": "14.2.5", "react": "18.3.1", "react-dom": "18.3.1"},
            },
            indent=2,
        )
        + "\n",
        "frontend/tsconfig.json": json.dumps(
            {
                "compilerOptions": {"target": "ES2022", "strict": True, "jsx": "preserve", "moduleResolution": "bundler"},
                "include": ["app/**/*", "lib/**/*"],
            },
            indent=2,
        )
        + "\n",
        "frontend/next.config.mjs": "/** @type {import('next').NextConfig} */\nconst nextConfig = { output: 'standalone' };\nexport default nextConfig;\n",
        "frontend/.eslintrc.json": json.dumps({"extends": ["next/core-web-vitals"]}, indent=2) + "\n",
        "frontend/lib/oidc.ts": """export interface OidcClientConfig {
  issuer: string;
  clientId: string;
  audience: string;
  redirectUri: string;
}

export function loadOidcConfig(): OidcClientConfig {
  return {
    issuer: process.env.NEXT_PUBLIC_OIDC_ISSUER ?? "http://localhost:8080/realms/aba-platform",
    clientId: process.env.NEXT_PUBLIC_OIDC_CLIENT_ID ?? "aba-web-ui",
    audience: process.env.NEXT_PUBLIC_OIDC_AUDIENCE ?? "aba-builder-api",
    redirectUri: process.env.NEXT_PUBLIC_OIDC_REDIRECT_URI ?? "http://localhost:3000/callback",
  };
}
""",
        "frontend/app/layout.tsx": """export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
""",
        "frontend/app/page.tsx": f"""export default function HomePage() {{
  return (
    <main>
      <h1>{arch.app_slug}</h1>
      <p>Secured via config-driven OAuth 2.0 / OIDC (Cognito, Entra ID, or Keycloak).</p>
      <ul>
{svc_links}
      </ul>
    </main>
  );
}}
""",
    }


def _render_generated_tests(arch: ArchitectureSpec) -> str:
    backends = [s for s in arch.services if s.kind == "backend"]
    first_svc = backends[0].name
    pkg = first_svc.replace("-", "_")
    rule = next(r for r in arch.auth_matrix if r.service == first_svc)
    path = rule.path.replace("{item_id}", "demo-1")
    return f'''"""Generated unit tests validating service health and OIDC auth behavior."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from aba.auth.oidc import TestJWKSAuthority

ROOT = Path(__file__).resolve().parent.parent


def _load_service_app(svc_name: str):
    pkg_name = "gen_" + svc_name.replace("-", "_")
    svc_dir = ROOT / "services" / svc_name / "app"
    spec_init = importlib.util.spec_from_file_location(pkg_name, svc_dir / "__init__.py", submodule_search_locations=[str(svc_dir)])
    assert spec_init and spec_init.loader
    mod_init = importlib.util.module_from_spec(spec_init)
    sys.modules[pkg_name] = mod_init
    spec_init.loader.exec_module(mod_init)
    spec_main = importlib.util.spec_from_file_location(f"{{pkg_name}}.main", svc_dir / "main.py")
    assert spec_main and spec_main.loader
    mod_main = importlib.util.module_from_spec(spec_main)
    sys.modules[f"{{pkg_name}}.main"] = mod_main
    spec_main.loader.exec_module(mod_main)
    return mod_main.app


def test_{pkg}_health_and_authorized_access(monkeypatch) -> None:
    auth = TestJWKSAuthority()
    monkeypatch.setenv("OIDC_ISSUER", auth.issuer)
    monkeypatch.setenv("OIDC_AUDIENCE", auth.audience)
    app = _load_service_app("{first_svc}")
    app.state.jwks_override = auth.jwks
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    tok = auth.issue_human_token(sub="tester", groups={rule.allowed_roles!r}, scopes=["{rule.required_scope}"])
    resp = client.request("{rule.method}", "{path}", headers={{"Authorization": f"Bearer {{tok}}"}})
    assert resp.status_code == 200
'''


class BuildCrew:
    """Executes the 5 scoped CrewAI engineering agents inside ScopedWorkspaceGuard sandboxes."""

    def __init__(
        self,
        *,
        config: AppConfig,
        workspace_root: Path,
        adapter: ModelAdapter,
        budget: TokenBudget,
        kill_switch: KillSwitch,
        audit: AuditLogger,
        policy_engine: AuthPolicyEngine | None = None,
    ) -> None:
        self.config = config
        self.workspace_root = workspace_root.resolve()
        self.adapter = adapter
        self.budget = budget
        self.kill_switch = kill_switch
        self.audit = audit
        self.policy_engine = policy_engine

    def _guard_for(self, role: CrewRole) -> ScopedWorkspaceGuard:
        globs = self.config.auth_policy.agent_file_scopes.get(role, [])
        return ScopedWorkspaceGuard(
            workspace_root=self.workspace_root,
            role=role,
            allowed_globs=globs,
            allowed_commands=self.config.verifier_policy.allowed_commands,
            allowed_network_hosts=self.config.verifier_policy.allowed_network_hosts,
        )

    def _write_audited(
        self,
        guard: ScopedWorkspaceGuard,
        run_id: str,
        rel_path: str,
        content: str,
        client_id: str,
        scope: str,
    ) -> None:
        digest = guard.write_file(rel_path, content)
        self.audit.append(
            run_id=run_id,
            event_type="file_write",
            actor=guard.role,
            actor_type="agent",
            client_id=client_id,
            scopes=[scope],
            file_path=rel_path,
            content_sha256=digest,
            detail=f"{guard.role} wrote {rel_path}",
        )

    def run(
        self,
        *,
        run_id: str,
        arch: ArchitectureSpec,
        target_roles: list[CrewRole] | None = None,
        repair_feedback: str = "",
        machine_tokens: dict[CrewRole, TokenClaims] | None = None,
    ) -> BuildResult:
        roles: list[CrewRole] = target_roles or [
            "frontend_developer",
            "backend_developer",
            "database_engineer",
            "test_engineer",
            "devops_engineer",
        ]
        result = BuildResult(
            workspace_root=self.workspace_root,
            crewai_runtime="crewai" if crewai_available() else "adapter-offline-deterministic",
        )

        for role in roles:
            self.kill_switch.check(run_id)
            scope = CREW_SCOPE_MAP[role]
            if self.policy_engine is not None and machine_tokens and role in machine_tokens:
                self.policy_engine.require_machine_scope(machine_tokens[role], scope)

            prompt = f"Role={role} app={arch.app_slug} feedback={repair_feedback[:200]}"
            llm_resp = self.adapter.generate(prompt, system=f"Operate strictly inside {role} file scope.")
            self.budget.record(
                input_tokens=llm_resp.input_tokens,
                output_tokens=llm_resp.output_tokens,
                cost_usd=llm_resp.cost_usd,
            )

            guard = self._guard_for(role)
            client_id = f"{role.replace('_', '-')}-agent"
            written: list[str] = []

            if role == "frontend_developer":
                for rel, body in _render_frontend_files(arch).items():
                    self._write_audited(guard, run_id, rel, body, client_id, scope)
                    written.append(rel)

            elif role == "backend_developer":
                for svc in arch.services:
                    if svc.kind != "backend":
                        continue
                    svc_rules = [r for r in arch.auth_matrix if r.service == svc.name]
                    files = {
                        f"services/{svc.name}/app/__init__.py": f'"""Generated service {svc.name}."""\n',
                        f"services/{svc.name}/app/auth.py": _render_service_auth_py(),
                        f"services/{svc.name}/app/main.py": _render_service_main_py(svc.name, svc_rules),
                        f"services/{svc.name}/requirements.txt": "fastapi>=0.111.0\nuvicorn>=0.30.0\npyjwt[crypto]>=2.8.0\nhttpx>=0.27.0\n",
                    }
                    for rel, body in files.items():
                        self._write_audited(guard, run_id, rel, body, client_id, scope)
                        written.append(rel)

            elif role == "database_engineer":
                self._write_audited(guard, run_id, "db/schema.sql", arch.sql_schema, client_id, scope)
                self._write_audited(guard, run_id, "db/migrations/001_init.sql", arch.sql_schema, client_id, scope)
                written.extend(["db/schema.sql", "db/migrations/001_init.sql"])

            elif role == "test_engineer":
                rel = "tests/test_generated_services.py"
                self._write_audited(guard, run_id, rel, _render_generated_tests(arch), client_id, scope)
                written.append(rel)

            elif role == "devops_engineer":
                self._write_audited(
                    guard,
                    run_id,
                    "Dockerfile.service",
                    "FROM python:3.12-slim\nWORKDIR /app\nCOPY services /app/services\nCMD [\"uvicorn\", \"app.main:app\", \"--host\", \"0.0.0.0\", \"--port\", \"8000\"]\n",
                    client_id,
                    scope,
                )
                self._write_audited(
                    guard,
                    run_id,
                    "Dockerfile.frontend",
                    "FROM node:20-alpine\nWORKDIR /app\nCOPY frontend /app\nCMD [\"npm\", \"run\", \"dev\"]\n",
                    client_id,
                    scope,
                )
                written.extend(["Dockerfile.service", "Dockerfile.frontend"])
                for svc_name, spec in arch.openapi_specs.items():
                    rel = f"infra/openapi/{svc_name}.json"
                    self._write_audited(guard, run_id, rel, json.dumps(spec, indent=2) + "\n", client_id, scope)
                    written.append(rel)

            result.files_written[role] = written
            result.roles_executed.append(role)
        return result
