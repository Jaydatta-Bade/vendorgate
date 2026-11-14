"""Request and response bodies of the HTTP API."""

import hashlib
import json
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from vendorgate.domain import (
    Decision,
    DecisionOutcome,
    ReviewDocuments,
    ReviewFinding,
    RiskScore,
    VendorRequestDraft,
)
from vendorgate.domain.base import DomainModel
from vendorgate.orchestrator.state import StepFailure
from vendorgate.store import RequestStatus


class SubmissionIn(DomainModel):
    """A new request with its documents as text."""

    request: VendorRequestDraft
    documents: ReviewDocuments

    def fingerprint(self) -> str:
        """Stable hash of the submission, used to detect idempotency-key reuse.

        Sets are sorted because their iteration order changes between runs.
        """
        body = self.model_dump(mode="json")
        body["request"]["data_categories"] = sorted(body["request"]["data_categories"])
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


class DecisionIn(DomainModel):
    """An approver's decision. A rejection needs a comment.

    The approver is the authenticated caller, so it is not part of the body.
    """

    outcome: DecisionOutcome
    comment: str | None = Field(default=None, min_length=1, max_length=2_000)

    def to_decision(self, request_id: UUID, *, approver: str) -> Decision:
        """Bind the decision to its request and approver (validates the rejection rule)."""
        return Decision(request_id=request_id, approver=approver, **self.model_dump())


class Links(BaseModel):
    """Where to follow a request."""

    self: str
    events: str


class AcceptedOut(BaseModel):
    """Response to a new submission; the review continues in the background."""

    request_id: UUID
    status: RequestStatus
    links: Links


class RequestOut(BaseModel):
    """Current state of a request.

    Findings and failures come from the review's checkpoint, so they are
    empty once retention has purged the documents; the score and decision
    are kept with the decision record.
    """

    request_id: UUID
    status: RequestStatus
    requester: str
    vendor_name: str
    product_name: str
    graph_version: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    documents_purged: bool
    score: RiskScore | None
    findings: list[ReviewFinding]
    failures: list[StepFailure]
    decision: Decision | None
    links: Links
