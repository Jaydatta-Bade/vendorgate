"""The intake request an employee submits for a new vendor tool."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import AfterValidator, AwareDatetime, Field, HttpUrl

from vendorgate.domain.base import DomainModel, utc_now
from vendorgate.domain.enums import DataCategory

# Shape check only (three uppercase letters); validating against the full
# ISO 4217 list would need a dependency for little gain.
CURRENCY_CODE_PATTERN = r"^[A-Z]{3}$"

# Validated as an HTTP(S) URL but stored as a plain string, so the model
# dumps to primitives that checkpoints and JSON encode without special cases.
type HttpUrlString = Annotated[str, AfterValidator(lambda value: str(HttpUrl(value)))]


class VendorRequestDraft(DomainModel):
    """What a requester describes. The system adds who asked, an id and a timestamp.

    `declares_ai_use` is the requester's own answer. The AI Governance agent
    decides independently whether the tool is an AI system.

    `annual_cost` is in `currency` (ISO 4217 code). Amounts are never
    converted; a currency that differs from the policy's spend thresholds is
    left to a human.
    """

    vendor_name: str = Field(min_length=1, max_length=200)
    product_name: str = Field(min_length=1, max_length=200)
    vendor_url: HttpUrlString | None = None
    use_case: str = Field(min_length=10, max_length=4_000)
    data_categories: frozenset[DataCategory] = Field(min_length=1)
    declares_ai_use: bool
    user_count: int = Field(ge=1, le=1_000_000)
    annual_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(pattern=CURRENCY_CODE_PATTERN)


class VendorRequest(VendorRequestDraft):
    """A request to adopt a SaaS or AI tool, as admitted for review.

    `requester` is the authenticated caller's subject (ADR-0004), never a
    value taken from the request body.
    """

    requester: str = Field(min_length=1, max_length=200)
    request_id: UUID = Field(default_factory=uuid4)
    submitted_at: AwareDatetime = Field(default_factory=utc_now)
