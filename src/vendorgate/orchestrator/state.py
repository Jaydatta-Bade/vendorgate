"""Graph state for one vendor review.

Each review branch writes its own key, so parallel branches never touch the
same value; only `failures` and `dropped_findings`, which several branches
may write, have reducers. `aggregate` then merges everything into one
ordered `findings` list for the rules.
"""

import operator
from typing import Annotated, TypedDict

from pydantic import Field

from vendorgate.domain import (
    AIGovernanceAssessment,
    ContractReview,
    Decision,
    ParsedRequest,
    PolicyReview,
    ReviewDocuments,
    ReviewFinding,
    ReviewTask,
    RiskScore,
    VendorRequest,
)
from vendorgate.domain.base import DomainModel

# Bump when state shape or node semantics change (ADR-0011). A run paused at
# approval resumes only if the version it started under is listed in
# RESUMABLE_GRAPH_VERSIONS; keep the previous version there while the new
# code can still finish its runs.
GRAPH_VERSION = "1"
RESUMABLE_GRAPH_VERSIONS = frozenset({GRAPH_VERSION})


class StepFailure(DomainModel):
    """A graph step that could not finish; the request still reaches a human."""

    step: str = Field(min_length=1, max_length=50)
    reason: str = Field(min_length=1, max_length=500)


class ReviewInput(TypedDict):
    """What a caller supplies to start a review. Text must already be redacted."""

    request: VendorRequest
    documents: ReviewDocuments


class ReviewBranch(TypedDict):
    """Input of one review node, delivered by `Send`."""

    task: ReviewTask


class ReviewState(TypedDict):
    """Full state of one review thread."""

    graph_version: str
    request: VendorRequest
    documents: ReviewDocuments
    intake_findings: list[ReviewFinding]
    parsed: ParsedRequest | None
    contract_review: ContractReview | None
    policy_review: PolicyReview | None
    ai_governance_review: AIGovernanceAssessment | None
    failures: Annotated[list[StepFailure], operator.add]
    dropped_findings: Annotated[int, operator.add]
    findings: list[ReviewFinding]
    score: RiskScore | None
    decision: Decision | None
