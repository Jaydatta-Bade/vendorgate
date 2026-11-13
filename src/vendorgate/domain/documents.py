"""Vendor-supplied documents attached to a request."""

from pydantic import Field

from vendorgate.domain.base import DomainModel

MAX_DOCUMENT_CHARS = 200_000


class ReviewDocuments(DomainModel):
    """Contract and security summary, as supplied by the vendor.

    The text is untrusted: it is redacted and scanned at intake, and fenced
    whenever it reaches a prompt (ADR-0007).
    """

    contract_text: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)
    security_summary: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)
