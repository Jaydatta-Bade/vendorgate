"""FastAPI dependencies shared by the routes: services, the caller, and access checks."""

from typing import Annotated
from uuid import UUID

import structlog
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from opentelemetry import trace

from vendorgate.api.problems import ProblemError
from vendorgate.api.services import Services
from vendorgate.auth import InvalidTokenError, RateLimiter, can_read
from vendorgate.common.telemetry import USER_ID
from vendorgate.domain import Caller
from vendorgate.store import RequestRecord

# auto_error=False so a missing token gets the same problem+json 401 as a bad one.
_bearer = HTTPBearer(auto_error=False, description="RS256 JWT from the identity provider")
_CHALLENGE = {"WWW-Authenticate": "Bearer"}


def get_services(request: Request) -> Services:
    """Services created by the app's lifespan."""
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]


async def require_caller(
    services: ServicesDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Caller:
    """The authenticated caller, or 401.

    Also binds the caller's subject to the log context and the request span,
    so every line logged and every trace for this request names the user.
    """
    if credentials is None:
        raise ProblemError(401, "a bearer token is required", headers=_CHALLENGE)
    try:
        caller = services.verifier.verify(credentials.credentials)
    except InvalidTokenError as exc:
        raise ProblemError(401, str(exc), title="Invalid token", headers=_CHALLENGE) from exc
    structlog.contextvars.bind_contextvars(user_id=caller.sub)
    trace.get_current_span().set_attribute(USER_ID, caller.sub)
    return caller


CallerDep = Annotated[Caller, Depends(require_caller)]


async def readable_request(
    request_id: UUID, caller: CallerDep, services: ServicesDep
) -> RequestRecord:
    """The request named in the path, if the caller may read it.

    Unknown and forbidden requests both answer 404, so ids cannot be probed.
    """
    record = await services.store.get(request_id)
    if record is None or not can_read(caller, record.requester):
        raise ProblemError(404, f"request {request_id} does not exist")
    return record


def enforce_rate_limit(limiter: RateLimiter, caller: Caller) -> None:
    """Answer 429 with Retry-After when the caller is over the limit."""
    retry_after = limiter.acquire(caller.sub)
    if retry_after is not None:
        seconds = max(1, round(retry_after))
        raise ProblemError(
            429,
            f"rate limit reached; retry in {seconds}s",
            headers={"Retry-After": str(seconds)},
        )
