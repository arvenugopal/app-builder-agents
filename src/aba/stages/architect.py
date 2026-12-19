"""Stage 2: Architect — service split, OpenAPI 3.1 contracts, SQL schema, auth matrix, ADRs, and Mermaid diagram."""

from __future__ import annotations

from typing import Any

from aba.governance.budget import TokenBudget
from aba.llm.adapters import ModelAdapter
from aba.models import (
    ADR,
    ArchitectureSpec,
    EndpointAuthRule,
    RequirementsSpec,
    ServiceDef,
)


def _openapi_for(service_name: str, rules: list[EndpointAuthRule]) -> dict[str, Any]:
    paths: dict[str, Any] = {
        "/health": {
            "get": {
                "summary": "Liveness probe",
                "security": [],
                "responses": {"200": {"description": "Service healthy"}},
            }
        }
    }
    for r in rules:
        if r.service != service_name:
            continue
        paths.setdefault(r.path, {})[r.method.lower()] = {
            "summary": r.description,
            "security": [{"oidcBearer": [r.required_scope]}],
            "x-allowed-roles": r.allowed_roles,
            "responses": {
                "200": {"description": "Success"},
                "401": {"description": "Missing, expired, or invalid JWT"},
                "403": {"description": "Insufficient role or scope"},
            },
        }
    return {
        "openapi": "3.1.0",
        "info": {"title": f"{service_name} API", "version": "0.1.0"},
        "paths": paths,
        "components": {
            "securitySchemes": {
                "oidcBearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                }
            }
        },
    }


def _blueprint(req: RequirementsSpec) -> tuple[list[ServiceDef], list[EndpointAuthRule], str]:
    slug = req.app_slug
    if slug == "expense-approval":
        services = [
            ServiceDef(name="frontend", kind="frontend", port=3000, description="Next.js App Router UI with OIDC PKCE login", folder="frontend", depends_on=["expenses-api", "approvals-api"]),
            ServiceDef(name="expenses-api", kind="backend", port=8001, description="Expense claim submission and reimbursement API", folder="services/expenses-api", depends_on=["postgres", "queue"]),
            ServiceDef(name="approvals-api", kind="backend", port=8002, description="Manager approval workflow service", folder="services/approvals-api", depends_on=["postgres", "queue"]),
            ServiceDef(name="notifications-api", kind="backend", port=8003, description="Mocked email notification worker/API", folder="services/notifications-api", depends_on=["queue"]),
            ServiceDef(name="postgres", kind="database", port=5432, description="PostgreSQL database for expenses and approvals", folder="db"),
            ServiceDef(name="queue", kind="queue", port=4566, description="Amazon SQS / local queue for approval events", folder="infra"),
        ]
        rules = [
            EndpointAuthRule(service="expenses-api", method="GET", path="/expenses", allowed_roles=["employee", "manager", "finance-admin"], required_scope="expenses:read", description="List expense claims"),
            EndpointAuthRule(service="expenses-api", method="POST", path="/expenses", allowed_roles=["employee", "finance-admin"], required_scope="expenses:write", description="Submit a new expense claim"),
            EndpointAuthRule(service="expenses-api", method="POST", path="/expenses/{item_id}/reimburse", allowed_roles=["finance-admin"], required_scope="expenses:reimburse", description="Mark approved expense reimbursed"),
            EndpointAuthRule(service="approvals-api", method="GET", path="/approvals", allowed_roles=["manager", "finance-admin"], required_scope="approvals:read", description="List pending approvals"),
            EndpointAuthRule(service="approvals-api", method="POST", path="/approvals/{item_id}/decide", allowed_roles=["manager", "finance-admin"], required_scope="approvals:decide", description="Approve or reject an expense claim"),
            EndpointAuthRule(service="notifications-api", method="GET", path="/notifications", allowed_roles=["manager", "finance-admin"], required_scope="notifications:read", description="List mocked outbound email notifications"),
        ]
        sql = """CREATE TABLE IF NOT EXISTS expenses (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    title TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'SGD',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    expense_id TEXT NOT NULL REFERENCES expenses(id),
    decider_sub TEXT NOT NULL,
    decision TEXT NOT NULL,
    comment TEXT DEFAULT '',
    decided_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""
        return services, rules, sql

    if slug == "room-booking":
        services = [
            ServiceDef(name="frontend", kind="frontend", port=3000, description="Next.js App Router UI with OIDC PKCE login", folder="frontend", depends_on=["bookings-api", "payments-mock-api"]),
            ServiceDef(name="bookings-api", kind="backend", port=8001, description="Room catalog and booking API", folder="services/bookings-api", depends_on=["postgres", "queue"]),
            ServiceDef(name="payments-mock-api", kind="backend", port=8002, description="Idempotent mocked payment & refund service", folder="services/payments-mock-api", depends_on=["postgres", "queue"]),
            ServiceDef(name="notifications-api", kind="backend", port=8003, description="Mocked email confirmation service", folder="services/notifications-api", depends_on=["queue"]),
            ServiceDef(name="postgres", kind="database", port=5432, description="PostgreSQL database for rooms, bookings, payments", folder="db"),
            ServiceDef(name="queue", kind="queue", port=4566, description="Amazon SQS / local queue for booking events", folder="infra"),
        ]
        rules = [
            EndpointAuthRule(service="bookings-api", method="GET", path="/rooms", allowed_roles=["guest", "host", "facility-admin"], required_scope="rooms:read", description="List available rooms"),
            EndpointAuthRule(service="bookings-api", method="POST", path="/rooms", allowed_roles=["host", "facility-admin"], required_scope="rooms:write", description="Create or update room listing"),
            EndpointAuthRule(service="bookings-api", method="POST", path="/bookings", allowed_roles=["guest", "host", "facility-admin"], required_scope="bookings:write", description="Create a booking"),
            EndpointAuthRule(service="payments-mock-api", method="POST", path="/payments/charge", allowed_roles=["guest", "facility-admin"], required_scope="payments:charge", description="Simulate idempotent booking payment"),
            EndpointAuthRule(service="payments-mock-api", method="POST", path="/payments/{item_id}/refund", allowed_roles=["facility-admin"], required_scope="payments:refund", description="Refund a mocked booking payment"),
            EndpointAuthRule(service="notifications-api", method="GET", path="/notifications", allowed_roles=["host", "facility-admin"], required_scope="notifications:read", description="Inspect mocked booking confirmation emails"),
        ]
        sql = """CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    hourly_rate_cents INTEGER NOT NULL,
    host_sub TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bookings (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id),
    guest_sub TEXT NOT NULL,
    slot_start TIMESTAMPTZ NOT NULL,
    slot_end TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed'
);

CREATE TABLE IF NOT EXISTS mock_payments (
    id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL REFERENCES bookings(id),
    idempotency_key TEXT UNIQUE NOT NULL,
    amount_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'paid'
);
"""
        return services, rules, sql

    # Default blueprint: todo-roles
    services = [
        ServiceDef(name="frontend", kind="frontend", port=3000, description="Next.js App Router UI with OIDC PKCE login", folder="frontend", depends_on=["tasks-api", "audit-api"]),
        ServiceDef(name="tasks-api", kind="backend", port=8001, description="Role-protected task management API", folder="services/tasks-api", depends_on=["postgres", "queue"]),
        ServiceDef(name="audit-api", kind="backend", port=8002, description="Read-only admin audit event API", folder="services/audit-api", depends_on=["postgres", "queue"]),
        ServiceDef(name="postgres", kind="database", port=5432, description="PostgreSQL database for tasks and audit events", folder="db"),
        ServiceDef(name="queue", kind="queue", port=4566, description="Amazon SQS / local queue for task mutation events", folder="infra"),
    ]
    rules = [
        EndpointAuthRule(service="tasks-api", method="GET", path="/tasks", allowed_roles=["viewer", "member", "admin"], required_scope="tasks:read", description="List tasks"),
        EndpointAuthRule(service="tasks-api", method="POST", path="/tasks", allowed_roles=["member", "admin"], required_scope="tasks:write", description="Create a new task"),
        EndpointAuthRule(service="tasks-api", method="PATCH", path="/tasks/{item_id}", allowed_roles=["member", "admin"], required_scope="tasks:write", description="Update task status"),
        EndpointAuthRule(service="tasks-api", method="DELETE", path="/tasks/{item_id}", allowed_roles=["admin"], required_scope="tasks:delete", description="Delete any task"),
        EndpointAuthRule(service="audit-api", method="GET", path="/audit", allowed_roles=["admin"], required_scope="audit:read", description="Inspect task audit log"),
    ]
    sql = """CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    title TEXT NOT NULL,
    completed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS task_audit_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    actor_sub TEXT NOT NULL,
    action TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""
    return services, rules, sql


def design_architecture(
    req: RequirementsSpec,
    *,
    adapter: ModelAdapter,
    budget: TokenBudget,
) -> ArchitectureSpec:
    resp = adapter.generate(
        f"Design architecture for {req.title} with roles {req.roles}",
        system="Produce microservice boundaries, OpenAPI contracts, SQL schema, OIDC auth matrix, and ADRs.",
    )
    budget.record(input_tokens=resp.input_tokens, output_tokens=resp.output_tokens, cost_usd=resp.cost_usd)

    services, rules, sql = _blueprint(req)
    backend_names = [s.name for s in services if s.kind == "backend"]
    openapi_specs = {name: _openapi_for(name, rules) for name in backend_names}

    adrs = [
        ADR(
            adr_id="ADR-001",
            title="Config-Driven OIDC with Cognito + Entra ID Federation (Keycloak Offline)",
            decision="Validate RS256 JWTs via JWKS at every FastAPI service using env-only issuer/audience/JWKS settings.",
            rationale="Keeps generated apps portable across Amazon Cognito, Microsoft Entra ID, and local Keycloak with zero code changes.",
        ),
        ADR(
            adr_id="ADR-002",
            title="Contract-First Multi-Service Split",
            decision=f"Split backend into {', '.join(backend_names)} behind explicit OpenAPI 3.1 contracts and per-endpoint role/scope guards.",
            rationale="Enables independent verification, least-privilege IAM roles, and strict blast-radius isolation.",
        ),
        ADR(
            adr_id="ADR-003",
            title="Asynchronous Event Decoupling via Queue",
            decision="Emit state-change notifications through SQS (local mock queue offline) instead of synchronous service chains.",
            rationale="Protects tail latency and provides dead-letter retry semantics for downstream workers.",
        ),
    ]

    lines = ["flowchart LR", '    IDP["OIDC IdP\\n(Cognito + Entra ID / Keycloak)"]', '    FE["Next.js Frontend\\n(Auth Code + PKCE)"]', "    IDP <--> FE"]
    for s in services:
        if s.kind == "backend":
            nid = s.name.replace("-", "_")
            lines.append(f'    {nid}["{s.name}\\n(FastAPI :{s.port})"]')
            lines.append(f"    FE -->|Bearer JWT| {nid}")
            lines.append(f"    IDP -.->|JWKS| {nid}")
    lines.append('    DB[("PostgreSQL")]')
    lines.append('    Q[["SQS / Queue"]]')
    for s in services:
        if s.kind == "backend":
            nid = s.name.replace("-", "_")
            if "postgres" in s.depends_on:
                lines.append(f"    {nid} --> DB")
            if "queue" in s.depends_on:
                lines.append(f"    {nid} --> Q")

    return ArchitectureSpec(
        app_slug=req.app_slug,
        services=services,
        openapi_specs=openapi_specs,
        sql_schema=sql,
        auth_matrix=rules,
        adrs=adrs,
        mermaid_diagram="\n".join(lines),
    )
