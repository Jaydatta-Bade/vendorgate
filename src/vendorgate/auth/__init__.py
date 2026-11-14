"""Authentication and authorization: who is calling and what they may do (ADR-0004, ADR-0013)."""

from vendorgate.auth.policy import (
    AccessDeniedError,
    can_read,
    check_can_decide,
    check_can_submit,
)
from vendorgate.auth.ratelimit import RateLimiter
from vendorgate.auth.tokens import (
    DelegatedTokenVerifier,
    InvalidTokenError,
    ServiceTokenIssuer,
    TokenVerifier,
    agent_audience,
)

__all__ = [
    "AccessDeniedError",
    "DelegatedTokenVerifier",
    "InvalidTokenError",
    "RateLimiter",
    "ServiceTokenIssuer",
    "TokenVerifier",
    "agent_audience",
    "can_read",
    "check_can_decide",
    "check_can_submit",
]
