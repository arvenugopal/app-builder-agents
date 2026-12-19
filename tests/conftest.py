"""Shared pytest fixtures including an ephemeral RS256 JWKS OIDC authority."""

from __future__ import annotations

from pathlib import Path

import pytest

from aba.auth.oidc import TestJWKSAuthority
from aba.auth.policy import AuthPolicyEngine
from aba.config import AppConfig, load_app_config


@pytest.fixture()
def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture()
def app_config(repo_root: Path) -> AppConfig:
    return load_app_config(repo_root)


@pytest.fixture()
def jwks_authority(app_config: AppConfig) -> TestJWKSAuthority:
    return TestJWKSAuthority(issuer=app_config.oidc.issuer, audience=app_config.oidc.audience)


@pytest.fixture()
def policy_engine(app_config: AppConfig) -> AuthPolicyEngine:
    return AuthPolicyEngine(
        app_config.auth_policy,
        max_machine_ttl_seconds=app_config.oidc.max_machine_token_ttl_seconds,
    )
