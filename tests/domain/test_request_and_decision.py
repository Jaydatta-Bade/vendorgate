from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from vendorgate.domain import (
    DataCategory,
    Decision,
    DecisionOutcome,
    RiskScore,
    RiskTier,
    VendorRequest,
)


def vendor_request(**overrides: Any) -> VendorRequest:
    fields: dict[str, Any] = {
        "requester": "mira.koenig@halden.example",
        "vendor_name": "Tallyboard Ltd",
        "product_name": "Tallyboard Teams",
        "use_case": "Kanban boards for the internal tools team.",
        "data_categories": {DataCategory.INTERNAL},
        "declares_ai_use": False,
        "user_count": 12,
        "annual_cost": "2400.00",
        "currency": "EUR",
    }
    return VendorRequest(**(fields | overrides))


def test_request_gets_an_id_and_aware_submission_time() -> None:
    request = vendor_request()

    assert request.request_id != vendor_request().request_id
    assert request.submitted_at.tzinfo is not None
    assert request.annual_cost == Decimal("2400.00")


def test_request_round_trips_through_json() -> None:
    original = vendor_request(data_categories={DataCategory.PERSONAL, DataCategory.FINANCIAL})

    restored = VendorRequest.model_validate_json(original.model_dump_json())

    assert restored == original


def test_request_needs_at_least_one_data_category() -> None:
    with pytest.raises(ValidationError, match="data_categories"):
        vendor_request(data_categories=set())


def test_request_rejects_naive_timestamps() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        vendor_request(submitted_at=datetime(2026, 11, 11, 9, 0))  # noqa: DTZ001


@pytest.mark.parametrize("cost", ["-1", "1.234"])
def test_request_rejects_invalid_cost(cost: str) -> None:
    with pytest.raises(ValidationError, match="annual_cost"):
        vendor_request(annual_cost=cost)


@pytest.mark.parametrize("currency", ["eur", "EURO", "€", ""])
def test_request_rejects_malformed_currency_code(currency: str) -> None:
    with pytest.raises(ValidationError, match="currency"):
        vendor_request(currency=currency)


def test_risk_score_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="reasons"):
        RiskScore(tier=RiskTier.LOW, reasons=(), rules_version="1")


def test_approval_needs_no_comment() -> None:
    decision = Decision(request_id=uuid4(), outcome=DecisionOutcome.APPROVED, approver="lead")

    assert decision.comment is None
    assert decision.decided_at.tzinfo is not None


def test_rejection_needs_a_comment() -> None:
    with pytest.raises(ValidationError, match="rejection needs a comment"):
        Decision(request_id=uuid4(), outcome=DecisionOutcome.REJECTED, approver="lead")
