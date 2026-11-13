"""The unit of work the orchestrator hands to each specialist."""

from vendorgate.domain.base import DomainModel
from vendorgate.domain.documents import ReviewDocuments
from vendorgate.domain.parsed import ParsedRequest
from vendorgate.domain.request import VendorRequest


class ReviewTask(DomainModel):
    """Everything a specialist may see, and nothing more.

    Specialists receive this instead of the whole graph state, so one review
    cannot read another's results. Text fields are already PII-redacted.
    `parsed` is None when request parsing failed; specialists still review.
    """

    request: VendorRequest
    documents: ReviewDocuments
    parsed: ParsedRequest | None
