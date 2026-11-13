from typing import Any

import pytest

from tests.factories import finding, governance_finding
from vendorgate.domain import AIRiskLevel, Framework, ReviewKind
from vendorgate.guardrails import (
    SpecialistOutputError,
    validate_ai_governance,
    validate_contract_review,
    validate_policy_review,
)


def as_json(**overrides: Any) -> dict[str, Any]:
    return finding(**overrides).model_dump(mode="json")


def governance_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ai_risk_level": "minimal",
        "results": [
            {"framework": str(f), "summary": f"{f} assessed.", "findings": []} for f in Framework
        ],
    }
    return payload | overrides


def test_keeps_valid_contract_findings() -> None:
    result = validate_contract_review({"findings": [as_json()]})

    assert len(result.value.findings) == 1
    assert result.dropped == 0


def test_drops_and_counts_uncited_findings() -> None:
    uncited = as_json()
    del uncited["citation"]

    result = validate_contract_review({"findings": [as_json(), uncited]})

    assert len(result.value.findings) == 1
    assert result.dropped == 1


def test_drops_findings_claiming_another_review() -> None:
    result = validate_policy_review({"findings": [as_json(review=ReviewKind.CONTRACT)]})

    assert result.value.findings == ()
    assert result.dropped == 1


@pytest.mark.parametrize("payload", [{}, {"findings": "none"}])
def test_rejects_payload_without_a_findings_list(payload: dict[str, Any]) -> None:
    with pytest.raises(SpecialistOutputError, match="no findings list"):
        validate_contract_review(payload)


def test_accepts_governance_assessment_and_drops_misfiled_findings() -> None:
    payload = governance_payload(ai_risk_level="high")
    eu = governance_finding(Framework.EU_AI_ACT).model_dump(mode="json")
    misfiled = governance_finding(Framework.NIST_AI_RMF).model_dump(mode="json")
    payload["results"][0]["findings"] = [eu, misfiled]

    result = validate_ai_governance(payload)

    assert result.value.ai_risk_level is AIRiskLevel.HIGH
    assert len(result.value.findings) == 1
    assert result.dropped == 1


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (governance_payload(results=None), "no results list"),
        (governance_payload(results=["x"]), "not an object"),
        (governance_payload(results=[{"framework": "gdpr"}]), "unknown framework"),
        (governance_payload(results=[{"framework": "eu_ai_act"}]), "invalid eu_ai_act result"),
        (governance_payload(ai_risk_level="spicy"), "invalid ai_governance assessment"),
    ],
)
def test_rejects_malformed_governance_payloads(payload: dict[str, Any], message: str) -> None:
    with pytest.raises(SpecialistOutputError, match=message):
        validate_ai_governance(payload)
