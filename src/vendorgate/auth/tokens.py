"""Verifying callers' JWTs and minting delegated tokens for the specialist agents.

Both directions use RS256 only. Pinning the algorithm closes the classic
confusions: `alg: none`, and an HS256 token "signed" with the public key.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key

from vendorgate.domain import Caller, ReviewKind, Role
from vendorgate.domain.base import utc_now

ALGORITHM = "RS256"
ORCHESTRATOR_ISSUER = "vendorgate-orchestrator"
_REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub"]


class InvalidTokenError(Exception):
    """A token was missing, malformed, expired, or not meant for this service."""


def agent_audience(kind: ReviewKind) -> str:
    """Audience of the delegated token for one specialist agent."""
    return f"vendorgate-agent-{kind}"


class TokenVerifier:
    """Checks a caller's RS256 JWT and turns it into a `Caller`.

    The token must carry `exp`, `iat`, `iss`, `aud` and `sub`; `roles` is
    an optional list. Role names this service does not know are ignored, so
    an identity provider can carry roles meant for other systems.
    """

    def __init__(self, public_key_pem: bytes, *, issuer: str, audience: str, leeway_s: float):
        key = load_pem_public_key(public_key_pem)
        if not isinstance(key, RSAPublicKey):
            raise ValueError("the JWT verification key must be an RSA public key")
        self._key = key
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_s

    def verify(self, token: str) -> Caller:
        """Return the caller named by a valid token.

        Raises:
            InvalidTokenError: with a reason that is safe to return to the client.
        """
        return _caller(self.claims(token))

    def claims(self, token: str) -> dict[str, Any]:
        """Return the verified claims of a token.

        Raises:
            InvalidTokenError: with a reason that is safe to return to the client.
        """
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._key,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": _REQUIRED_CLAIMS},
            )
        except jwt.InvalidTokenError as exc:
            raise InvalidTokenError(f"{type(exc).__name__}: {exc}") from exc
        return claims


class DelegatedTokenVerifier:
    """Checks a token minted by `ServiceTokenIssuer`, on the agent's side.

    Accepts only tokens from the orchestrator, for this agent's audience,
    that name the orchestrator as the actor.
    """

    def __init__(self, public_key_pem: bytes, *, audience: str, leeway_s: float = 30.0):
        self._verifier = TokenVerifier(
            public_key_pem, issuer=ORCHESTRATOR_ISSUER, audience=audience, leeway_s=leeway_s
        )

    def verify(self, token: str) -> Caller:
        """Return the user the orchestrator acts for.

        Raises:
            InvalidTokenError: if the token is invalid or names no orchestrator actor.
        """
        claims = self._verifier.claims(token)
        actor = claims.get("act")
        if not isinstance(actor, dict) or actor.get("sub") != ORCHESTRATOR_ISSUER:
            raise InvalidTokenError("token does not name the orchestrator as actor")
        return _caller(claims)


class ServiceTokenIssuer:
    """Mints short-lived tokens with which the orchestrator calls an agent for a user.

    `sub` is the user and `act.sub` names the orchestrator acting for them
    (the RFC 8693 "act" claim), so an agent can authorize as the user while
    knowing who relayed the call. Each token is valid for one agent only.
    """

    def __init__(
        self,
        private_key_pem: bytes,
        *,
        ttl_s: float,
        issuer: str = ORCHESTRATOR_ISSUER,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        key = load_pem_private_key(private_key_pem, password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError("the service signing key must be an RSA private key")
        self._key = key
        self._ttl = timedelta(seconds=ttl_s)
        self._issuer = issuer
        self._clock = clock

    def for_agent(self, kind: ReviewKind, caller: Caller) -> str:
        """A token for the `kind` agent to act on behalf of `caller`."""
        now = self._clock()
        claims: dict[str, Any] = {
            "iss": self._issuer,
            "sub": caller.sub,
            "aud": agent_audience(kind),
            "iat": now,
            "nbf": now,
            "exp": now + self._ttl,
            "jti": uuid4().hex,
            "act": {"sub": self._issuer},
            "roles": sorted(caller.roles),
        }
        return jwt.encode(claims, self._key, algorithm=ALGORITHM)


def _caller(claims: dict[str, Any]) -> Caller:
    return Caller(sub=claims["sub"], roles=_known_roles(claims.get("roles", [])))


def _known_roles(raw: object) -> frozenset[Role]:
    if not isinstance(raw, list):
        raise InvalidTokenError("the roles claim must be a list")
    return frozenset(Role(role) for role in raw if role in Role)
