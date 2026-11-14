"""Rows read from the store."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from vendorgate.domain import Decision, RiskScore


class RequestStatus(StrEnum):
    """Lifecycle of a request.

    `deciding` is held while one decision resumes the graph, so a second,
    concurrent decision finds the request already claimed.
    """

    RUNNING = "running"
    AWAITING_DECISION = "awaiting_decision"
    DECIDING = "deciding"
    DECIDED = "decided"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class RequestRecord:
    """A row of `requests`."""

    request_id: UUID
    requester: str
    vendor_name: str
    product_name: str
    status: RequestStatus
    graph_version: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    documents_purged_at: datetime | None


@dataclass(frozen=True, slots=True)
class Admission:
    """Result of admitting a request; `created` is false on an idempotent replay."""

    record: RequestRecord
    created: bool


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """A row of `audit_events`."""

    event_id: int
    request_id: UUID
    event_type: str
    actor: str
    payload: dict[str, Any]
    created_at: datetime


class IdempotencyConflictError(Exception):
    """An idempotency key was reused with a different submission."""


@dataclass(frozen=True, slots=True)
class RecordedDecision:
    """A row of `decisions`: the human decision and what it was based on."""

    decision: Decision
    score: RiskScore
    versions: dict[str, str]
