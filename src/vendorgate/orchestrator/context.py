"""Run-scoped dependencies handed to nodes through LangGraph's `Runtime`."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from vendorgate.domain import Decision, RiskScore
from vendorgate.orchestrator.parsing import RequestParser
from vendorgate.orchestrator.specialists import SpecialistClient


class DecisionRecorder(Protocol):
    """Durable record of a human decision; implemented by `store.ReviewStore`."""

    async def record_decision(
        self, decision: Decision, score: RiskScore, versions: Mapping[str, str]
    ) -> None:
        """Store the decision and its audit entry atomically. Must be idempotent."""
        ...


@dataclass(frozen=True, slots=True)
class ReviewContext:
    """Clients and limits for one run. Not checkpointed; supply it on every invoke.

    `versions` names what produced the result (model, prompt version) and is
    stored with the decision; the graph and rules versions are added by `act`.
    """

    parser: RequestParser
    specialists: SpecialistClient
    recorder: DecisionRecorder
    review_timeout_s: float
    policy_currency: str
    versions: Mapping[str, str]
