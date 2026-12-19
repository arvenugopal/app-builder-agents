"""Configuration loader for App Builder Agents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in (here, *here.parents):
        if (parent / "config" / "settings.yaml").exists():
            return parent
    return Path.cwd()


class OrchestratorConfig(BaseModel):
    max_repair_rounds: int = 3
    max_tokens_per_run: int = 120_000
    max_cost_usd_per_run: float = 2.50
    workspaces_dir: str = "./workspaces"
    kill_switch_file: str = "./workspaces/.kill_switch"


class LlmConfig(BaseModel):
    default_provider: str = "mock"
    bedrock_region: str = "ap-southeast-1"
    bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"
    anthropic_model: str = "claude-3-5-sonnet-20241022"
    openai_model: str = "gpt-4o-mini"


class OidcConfig(BaseModel):
    issuer: str = "http://localhost:8080/realms/aba-platform"
    audience: str = "aba-builder-api"
    jwks_url: str = "http://localhost:8080/realms/aba-platform/protocol/openid-connect/certs"
    token_endpoint: str = "http://localhost:8080/realms/aba-platform/protocol/openid-connect/token"  # noqa: S105
    device_auth_endpoint: str = "http://localhost:8080/realms/aba-platform/protocol/openid-connect/auth/device"
    web_client_id: str = "aba-web-ui"
    cli_client_id: str = "aba-cli"
    max_machine_token_ttl_seconds: int = 900


class AuthPolicyConfig(BaseModel):
    checkpoint_roles: dict[str, list[str]] = Field(default_factory=dict)
    machine_clients: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    agent_file_scopes: dict[str, list[str]] = Field(default_factory=dict)


class VerifierPolicyConfig(BaseModel):
    allowed_commands: list[str] = Field(default_factory=list)
    allowed_network_hosts: list[str] = Field(default_factory=list)
    blocking_checks: list[str] = Field(default_factory=list)


class AppConfig(BaseModel):
    orchestrator: OrchestratorConfig = Field(default_factory=OrchestratorConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    oidc: OidcConfig = Field(default_factory=OidcConfig)
    auth_policy: AuthPolicyConfig = Field(default_factory=AuthPolicyConfig)
    verifier_policy: VerifierPolicyConfig = Field(default_factory=VerifierPolicyConfig)
    repo_root: Path = Field(default_factory=find_repo_root)


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ABA_", extra="ignore")

    llm_provider: str | None = None
    database_url: str = "sqlite:///./aba_local.db"
    workspaces_dir: str = "./workspaces"
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    kill_switch: bool = False


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return raw if isinstance(raw, dict) else {}


def load_app_config(root: Path | None = None) -> AppConfig:
    repo_root = root or find_repo_root()
    base = load_yaml(repo_root / "config" / "settings.yaml")
    auth_p = load_yaml(repo_root / "config" / "auth_policy.yaml")
    ver_p = load_yaml(repo_root / "config" / "verifier_policy.yaml")
    cfg = AppConfig.model_validate({**base, "auth_policy": auth_p, "verifier_policy": ver_p})
    cfg.repo_root = repo_root
    return cfg


def load_env_settings() -> EnvSettings:
    return EnvSettings()
