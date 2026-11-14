"""Boundary to the three specialist agents.

Phase 5 replaces the stub with an A2A client; nodes depend only on the
protocol. Payloads are raw JSON because that is what crosses the wire, and
the output guardrail validates them inside the graph.
"""

from collections.abc import Mapping
from typing import Protocol

from vendorgate.domain import Framework, ReviewKind, ReviewTask

type SpecialistPayload = Mapping[str, object]


class SpecialistError(Exception):
    """A specialist could not complete its review."""


class SpecialistClient(Protocol):
    """Sends one review task to the specialist for `kind`."""

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        """Return the specialist's raw JSON payload.

        `token` is the delegated bearer token for this agent and user
        (ADR-0013); the client sends it with the call.

        Raises:
            SpecialistError: if the specialist fails or is unavailable.
        """
        ...


def empty_payload(kind: ReviewKind) -> SpecialistPayload:
    """A well-formed payload with no findings, as a specialist would send it."""
    if kind is not ReviewKind.AI_GOVERNANCE:
        return {"findings": []}
    return {
        "ai_risk_level": "minimal",
        "results": [
            {"framework": str(f), "summary": "Stub assessment.", "findings": []} for f in Framework
        ],
    }


class StubSpecialistClient:
    """Returns canned payloads, or raises canned errors, per review kind.

    Used until the A2A agents exist (Phase 5) and in tests. Kinds without a
    canned outcome get an empty, valid payload.
    """

    def __init__(
        self, outcomes: Mapping[ReviewKind, SpecialistPayload | Exception] | None = None
    ) -> None:
        self._outcomes = dict(outcomes or {})

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        """Return the canned payload for `kind`, or raise its canned error."""
        outcome = self._outcomes.get(kind, empty_payload(kind))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class DisabledSpecialistClient:
    """For a review switched off in settings: always fails, so a human looks instead."""

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        """Raise: the agent is disabled."""
        raise SpecialistError(f"{kind} agent is disabled by configuration")


class RoutingSpecialistClient:
    """Sends each review kind to the client configured for it."""

    def __init__(self, routes: Mapping[ReviewKind, SpecialistClient]) -> None:
        self._routes = dict(routes)

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        """Delegate to the client for `kind`."""
        return await self._routes[kind].review(kind, task, token=token)
