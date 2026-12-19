"""Core Pydantic contracts for Stages 1-7, OIDC identities, governance, and evaluation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CheckpointName = Literal["requirements", "architecture", "release"]
CrewRole = Literal[
    "frontend_developer",
    "backend_developer",
    "database_engineer",
    "test_engineer",
    "devops_engineer",
]


class TokenClaims(BaseModel):
    sub: str
    iss: str
    aud: str
    exp: int
    iat: int
    groups: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)
    client_id: str | None = None
    token_use: Literal["access", "id", "machine"] = "access"  # noqa: S105


class ApprovalRecord(BaseModel):
    checkpoint: CheckpointName
    decision: Literal["approve", "reject"]
    user_id: str
    groups: list[str]
    comment: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserStory(BaseModel):
    story_id: str
    role: str
    action: str
    outcome: str
    acceptance_criteria: list[str]


class RequirementsSpec(BaseModel):
    app_slug: str
    title: str
    summary: str
    roles: list[str]
    user_stories: list[UserStory]
    non_functional: dict[str, str]
    clarifying_questions: list[str] = Field(default_factory=list)
    needs_clarification: bool = False


class ServiceDef(BaseModel):
    name: str
    kind: Literal["frontend", "backend", "database", "queue"]
    port: int
    description: str
    folder: str
    depends_on: list[str] = Field(default_factory=list)


class EndpointAuthRule(BaseModel):
    service: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str
    allowed_roles: list[str]
    required_scope: str
    description: str


class ADR(BaseModel):
    adr_id: str
    title: str
    status: Literal["accepted", "proposed"] = "accepted"
    decision: str
    rationale: str


class ArchitectureSpec(BaseModel):
    app_slug: str
    services: list[ServiceDef]
    openapi_specs: dict[str, dict[str, Any]]
    sql_schema: str
    auth_matrix: list[EndpointAuthRule]
    adrs: list[ADR]
    mermaid_diagram: str


class AuditEntry(BaseModel):
    seq: int
    run_id: str
    event_type: str
    actor: str
    actor_type: Literal["human", "agent", "system"]
    client_id: str | None = None
    scopes: list[str] = Field(default_factory=list)
    file_path: str | None = None
    content_sha256: str | None = None
    detail: str
    timestamp: str
    prev_hash: str
    entry_hash: str
