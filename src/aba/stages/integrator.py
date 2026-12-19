"""Stage 4: Integrator — full-stack docker-compose, seed data, and OpenAPI contract tests."""

from __future__ import annotations

from pathlib import Path

import yaml

from aba.governance.audit import AuditLogger
from aba.models import ArchitectureSpec


def integrate_app(
    *,
    run_id: str,
    arch: ArchitectureSpec,
    workspace_root: Path,
    audit: AuditLogger,
) -> list[str]:
    written: list[str] = []

    compose_services: dict = {
        "postgres": {
            "image": "postgres:16-alpine",
            "environment": {
                "POSTGRES_DB": arch.app_slug.replace("-", "_"),
                "POSTGRES_USER": "app_demo",
                "POSTGRES_PASSWORD": "local_demo_only_change_in_prod",
            },
            "ports": ["5432:5432"],
            "volumes": ["./db/schema.sql:/docker-entrypoint-initdb.d/01_schema.sql:ro", "./db/seed.sql:/docker-entrypoint-initdb.d/02_seed.sql:ro"],
        },
        "queue": {
            "image": "localstack/localstack:3.5",
            "environment": {"SERVICES": "sqs"},
            "ports": ["4566:4566"],
        },
        "keycloak": {
            "image": "quay.io/keycloak/keycloak:25.0",
            "command": ["start-dev", "--import-realm"],
            "environment": {"KEYCLOAK_ADMIN": "admin", "KEYCLOAK_ADMIN_PASSWORD": "admin_local_only"},
            "ports": ["8080:8080"],
        },
    }
    for s in arch.services:
        if s.kind == "backend":
            compose_services[s.name] = {
                "build": {"context": ".", "dockerfile": "Dockerfile.service"},
                "environment": {
                    "OIDC_ISSUER": "http://keycloak:8080/realms/aba-platform",
                    "OIDC_AUDIENCE": "aba-builder-api",
                    "OIDC_JWKS_URL": "http://keycloak:8080/realms/aba-platform/protocol/openid-connect/certs",
                },
                "ports": [f"{s.port}:{s.port}"],
                "depends_on": ["postgres", "queue", "keycloak"],
            }
        elif s.kind == "frontend":
            compose_services["frontend"] = {
                "build": {"context": ".", "dockerfile": "Dockerfile.frontend"},
                "environment": {
                    "NEXT_PUBLIC_OIDC_ISSUER": "http://localhost:8080/realms/aba-platform",
                    "NEXT_PUBLIC_OIDC_CLIENT_ID": "aba-web-ui",
                    "NEXT_PUBLIC_OIDC_AUDIENCE": "aba-builder-api",
                },
                "ports": ["3000:3000"],
            }

    compose_path = workspace_root / "docker-compose.yml"
    compose_path.write_text(yaml.safe_dump({"services": compose_services}, sort_keys=False), encoding="utf-8")
    written.append("docker-compose.yml")

    seed_path = workspace_root / "db" / "seed.sql"
    seed_path.parent.mkdir(parents=True, exist_ok=True)
    seed_path.write_text(
        f"-- Synthetic seed data for {arch.app_slug}\nSELECT 'seed_initialized_{arch.app_slug}' AS status;\n",
        encoding="utf-8",
    )
    written.append("db/seed.sql")

    contract_test = '''"""Generated OpenAPI contract verification tests."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_app(svc_name: str):
    pkg = "contract_" + svc_name.replace("-", "_")
    svc_dir = ROOT / "services" / svc_name / "app"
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


def test_all_openapi_contracts_match_routes() -> None:
    for spec_file in sorted((ROOT / "infra" / "openapi").glob("*.json")):
        svc_name = spec_file.stem
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        app = _load_app(svc_name)
        live_paths = {getattr(r, "path", "") for r in app.routes}
        for path in spec["paths"]:
            assert path in live_paths, f"{svc_name} missing OpenAPI path {path}"
'''
    ct_path = workspace_root / "tests" / "test_contracts.py"
    ct_path.parent.mkdir(parents=True, exist_ok=True)
    ct_path.write_text(contract_test, encoding="utf-8")
    written.append("tests/test_contracts.py")

    audit.append(
        run_id=run_id,
        event_type="integrate_complete",
        actor="integrator-agent",
        actor_type="agent",
        client_id="integrator-agent",
        scopes=["aba:integrate"],
        detail=f"Integrated docker-compose.yml, db/seed.sql, and OpenAPI contract tests for {arch.app_slug}",
    )
    return written
