"""Unit tests for RS256 OIDC JWT validation, PKCE, negative token cases, RBAC checkpoints, and machine scopes."""

from __future__ import annotations

import jwt
import pytest

from aba.auth.oidc import TestJWKSAuthority, generate_pkce_pair
from aba.auth.policy import AuthorizationError, AuthPolicyEngine


def test_pkce_pair_format() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 40
    assert len(challenge) == 43
    assert verifier != challenge


def test_jwt_validator_rejects_expired_tampered_wrong_issuer_and_wrong_aud(
    jwks_authority: TestJWKSAuthority,
) -> None:
    validator = jwks_authority.make_validator()

    good = jwks_authority.issue_human_token(sub="alice", groups=["architect"])
    claims = validator.validate(good)
    assert claims.sub == "alice"
    assert claims.groups == ["architect"]

    expired = jwks_authority.issue_human_token(sub="alice", groups=["architect"], ttl_seconds=-10)
    with pytest.raises(jwt.ExpiredSignatureError):
        validator.validate(expired)

    wrong_iss = jwks_authority.issue_human_token(sub="alice", groups=["architect"], issuer="https://evil.example")
    with pytest.raises(jwt.InvalidIssuerError):
        validator.validate(wrong_iss)

    wrong_aud = jwks_authority.issue_human_token(sub="alice", groups=["architect"], audience="other-api")
    with pytest.raises(jwt.InvalidAudienceError):
        validator.validate(wrong_aud)

    parts = good.split(".")
    tampered = f"{parts[0]}.{parts[1]}.{'A' * len(parts[2])}"
    with pytest.raises(jwt.InvalidSignatureError):
        validator.validate(tampered)


def test_checkpoint_rbac_and_machine_identity_scopes(
    jwks_authority: TestJWKSAuthority, policy_engine: AuthPolicyEngine
) -> None:
    validator = jwks_authority.make_validator()

    req_tok = validator.validate(jwks_authority.issue_human_token(sub="u1", groups=["requester"]))
    policy_engine.require_checkpoint_role(req_tok, "requirements")
    with pytest.raises(AuthorizationError):
        policy_engine.require_checkpoint_role(req_tok, "architecture")
    with pytest.raises(AuthorizationError):
        policy_engine.require_checkpoint_role(req_tok, "release")

    arch_tok = validator.validate(jwks_authority.issue_human_token(sub="u2", groups=["architect"]))
    policy_engine.require_checkpoint_role(arch_tok, "architecture")

    admin_tok = validator.validate(jwks_authority.issue_human_token(sub="u3", groups=["admin"]))
    for cp in ("requirements", "architecture", "release"):
        policy_engine.require_checkpoint_role(admin_tok, cp)  # type: ignore[arg-type]

    mach_ok = validator.validate(
        jwks_authority.issue_machine_token(client_id="backend-developer-agent", scopes=["aba:build:backend"], ttl_seconds=600)
    )
    policy_engine.require_machine_scope(mach_ok, "aba:build:backend")
    with pytest.raises(AuthorizationError):
        policy_engine.require_machine_scope(mach_ok, "aba:release")

    mach_long = validator.validate(
        jwks_authority.issue_machine_token(client_id="backend-developer-agent", scopes=["aba:build:backend"], ttl_seconds=3600)
    )
    with pytest.raises(AuthorizationError, match="TTL"):
        policy_engine.require_machine_scope(mach_long, "aba:build:backend")
