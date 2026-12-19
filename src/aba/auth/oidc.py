"""OAuth 2.0 / OIDC helpers: RS256 JWKS validator, PKCE (S256), Device Code, Client Credentials, and TestJWKSAuthority."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from aba.models import TokenClaims


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge) pair for Web UI login."""
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def request_device_code(
    device_auth_endpoint: str,
    client_id: str,
    scope: str = "openid profile email",
) -> dict[str, Any]:
    """Initiate OAuth 2.0 Device Authorization Grant (RFC 8628) for CLI login."""
    resp = httpx.post(
        device_auth_endpoint,
        data={"client_id": client_id, "scope": scope},
        timeout=10.0,
    )
    resp.raise_for_status()
    return dict(resp.json())


def poll_device_token(
    token_endpoint: str,
    client_id: str,
    device_code: str,
) -> dict[str, Any]:
    """Exchange device_code for OIDC tokens (caller loops according to interval)."""
    resp = httpx.post(
        token_endpoint,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "client_id": client_id,
            "device_code": device_code,
        },
        timeout=10.0,
    )
    return dict(resp.json())


def fetch_client_credentials_token(
    token_endpoint: str,
    client_id: str,
    client_secret: str,
    scopes: list[str],
) -> dict[str, Any]:
    """Fetch a short-lived machine identity token via OAuth 2.0 client_credentials."""
    resp = httpx.post(
        token_endpoint,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": " ".join(scopes),
        },
        timeout=10.0,
    )
    resp.raise_for_status()
    return dict(resp.json())


class OIDCJWTValidator:
    """Strict RS256 JWKS JWT validator verifying signature, iss, aud, exp, and claims."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks: dict[str, Any] | None = None,
        jwks_url: str | None = None,
    ) -> None:
        self.issuer = issuer
        self.audience = audience
        self._jwks = jwks
        self.jwks_url = jwks_url

    def _load_jwks(self) -> dict[str, Any]:
        if self._jwks is not None:
            return self._jwks
        if not self.jwks_url:
            raise ValueError("OIDCJWTValidator requires either jwks dict or jwks_url")
        resp = httpx.get(self.jwks_url, timeout=10.0)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        self._jwks = data
        return data

    def validate(self, token: str) -> TokenClaims:
        if not token or token.count(".") != 2:
            raise jwt.InvalidTokenError("Malformed or missing bearer token")

        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError(f"Unsupported JWT algorithm: {header.get('alg')}")

        kid = header.get("kid")
        jwks = self._load_jwks()
        matching_key = None
        for key in jwks.get("keys", []):
            if key.get("kid") == kid:
                matching_key = RSAAlgorithm.from_jwk(key)
                break
        if matching_key is None:
            raise jwt.InvalidKeyError(f"Unknown signing key kid={kid}")

        payload = jwt.decode(
            token,
            key=matching_key,  # type: ignore[arg-type]
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        raw_groups = payload.get("groups") or payload.get("cognito:groups") or []
        raw_scope = payload.get("scope", "")
        scopes = [s for s in str(raw_scope).split() if s] if isinstance(raw_scope, str) else list(raw_scope)
        aud_val = payload["aud"]
        aud_str = aud_val[0] if isinstance(aud_val, list) else str(aud_val)
        return TokenClaims(
            sub=str(payload["sub"]),
            iss=str(payload["iss"]),
            aud=aud_str,
            exp=int(payload["exp"]),
            iat=int(payload["iat"]),
            groups=[str(g) for g in raw_groups],
            scopes=scopes,
            client_id=str(payload["client_id"]) if payload.get("client_id") else None,
            token_use="machine" if payload.get("token_use") == "machine" else "access",
        )


class TestJWKSAuthority:
    """Ephemeral RS256 OIDC issuer used strictly for local unit/integration and negative auth tests."""

    __test__ = False

    def __init__(self, issuer: str = "http://localhost:8080/realms/aba-platform", audience: str = "aba-builder-api") -> None:
        self.issuer = issuer
        self.audience = audience
        self.kid = "aba-test-rs256-key-1"
        self._private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._public_key = self._private_key.public_key()
        self._private_pem = self._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        pub_jwk = RSAAlgorithm.to_jwk(self._public_key, as_dict=True)
        pub_jwk["kid"] = self.kid
        pub_jwk["alg"] = "RS256"
        pub_jwk["use"] = "sig"
        self.jwks: dict[str, Any] = {"keys": [pub_jwk]}

    def make_validator(self) -> OIDCJWTValidator:
        return OIDCJWTValidator(issuer=self.issuer, audience=self.audience, jwks=self.jwks)

    def issue_human_token(
        self,
        *,
        sub: str,
        groups: list[str],
        scopes: list[str] | None = None,
        ttl_seconds: int = 900,
        issuer: str | None = None,
        audience: str | None = None,
    ) -> str:
        now = int(time.time())
        payload = {
            "sub": sub,
            "iss": issuer or self.issuer,
            "aud": audience or self.audience,
            "iat": now,
            "exp": now + ttl_seconds,
            "groups": groups,
            "scope": " ".join(scopes or ["openid", "profile"]),
            "token_use": "access",
        }
        return str(jwt.encode(payload, self._private_pem, algorithm="RS256", headers={"kid": self.kid}))

    def issue_machine_token(
        self,
        *,
        client_id: str,
        scopes: list[str],
        ttl_seconds: int = 600,
    ) -> str:
        now = int(time.time())
        payload = {
            "sub": f"service:{client_id}",
            "client_id": client_id,
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "exp": now + ttl_seconds,
            "groups": [],
            "scope": " ".join(scopes),
            "token_use": "machine",
        }
        return str(jwt.encode(payload, self._private_pem, algorithm="RS256", headers={"kid": self.kid}))
