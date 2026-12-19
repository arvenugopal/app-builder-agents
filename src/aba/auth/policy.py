"""RBAC policy engine enforcing checkpoint approvals and agent machine-identity scopes."""

from __future__ import annotations

from aba.config import AuthPolicyConfig
from aba.models import CheckpointName, TokenClaims


class AuthorizationError(PermissionError):
    """Raised when a verified identity lacks the required role group or OAuth scope."""


class AuthPolicyEngine:
    def __init__(self, policy: AuthPolicyConfig, max_machine_ttl_seconds: int = 900) -> None:
        self.policy = policy
        self.max_machine_ttl_seconds = max_machine_ttl_seconds

    def require_checkpoint_role(self, claims: TokenClaims, checkpoint: CheckpointName) -> None:
        allowed = set(self.policy.checkpoint_roles.get(checkpoint, ["admin"]))
        if not (set(claims.groups) & allowed):
            raise AuthorizationError(
                f"User '{claims.sub}' with groups {claims.groups} lacks required role "
                f"{sorted(allowed)} for checkpoint '{checkpoint}'."
            )

    def require_machine_scope(self, claims: TokenClaims, required_scope: str) -> None:
        if claims.token_use != "machine":  # noqa: S105
            raise AuthorizationError(f"Expected machine identity token, got '{claims.token_use}'.")
        if claims.exp - claims.iat > self.max_machine_ttl_seconds:
            raise AuthorizationError(
                f"Machine token TTL ({claims.exp - claims.iat}s) exceeds maximum "
                f"{self.max_machine_ttl_seconds}s."
            )
        if required_scope not in claims.scopes:
            raise AuthorizationError(
                f"Machine client '{claims.client_id}' lacks required scope '{required_scope}'."
            )
