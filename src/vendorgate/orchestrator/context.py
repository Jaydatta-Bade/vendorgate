"""Run-scoped dependencies handed to nodes through LangGraph's `Runtime`."""

from dataclasses import dataclass

from vendorgate.orchestrator.parsing import RequestParser
from vendorgate.orchestrator.specialists import SpecialistClient


@dataclass(frozen=True, slots=True)
class ReviewContext:
    """Clients and limits for one run. Not checkpointed; supply it on every invoke."""

    parser: RequestParser
    specialists: SpecialistClient
    review_timeout_s: float
    policy_currency: str
