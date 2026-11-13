"""Structured reading of a request's free text, produced by one LLM call."""

from pydantic import Field

from vendorgate.domain.base import DomainModel
from vendorgate.domain.enums import AffectedGroup


class ParsedRequest(DomainModel):
    """What the requester's use case means for review.

    This is extraction only: it never sets a risk tier. Specialists use it as
    context alongside the structured request.
    """

    summary: str = Field(
        min_length=1, max_length=500, description="One or two sentences on what the tool will do."
    )
    affected_groups: tuple[AffectedGroup, ...] = Field(
        default=(), description="People whose data or outcomes the tool touches; empty if none."
    )
    automated_decisions_about_people: bool = Field(
        description="True if the tool's output decides or ranks outcomes for individual people."
    )
    open_questions: tuple[str, ...] = Field(
        default=(),
        max_length=5,
        description="Facts a reviewer would need that the request does not state.",
    )
