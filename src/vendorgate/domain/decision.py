"""Rules output and the human decision that follows it."""

from typing import Self
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from vendorgate.domain.base import DomainModel, utc_now
from vendorgate.domain.enums import DecisionOutcome, Recommendation, RiskTier


class RiskScore(DomainModel):
    """Tier computed by the deterministic rules (ADR-0002).

    `reasons` lists the rules that fired, so an approver can see why. A failed
    step or an injection attempt sets `manual_review_required` instead of
    failing the request.
    """

    tier: RiskTier
    recommendation: Recommendation
    reasons: tuple[str, ...] = Field(min_length=1)
    rules_version: str = Field(min_length=1, max_length=50)
    manual_review_required: bool = False


class Decision(DomainModel):
    """A human approver's decision on a request. Rejections must say why."""

    request_id: UUID
    outcome: DecisionOutcome
    approver: str = Field(min_length=1, max_length=200)
    comment: str | None = Field(default=None, min_length=1, max_length=2_000)
    decided_at: AwareDatetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _require_reason_for_rejection(self) -> Self:
        if self.outcome is DecisionOutcome.REJECTED and self.comment is None:
            raise ValueError("a rejection needs a comment explaining why")
        return self
