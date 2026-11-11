import pytest
from pydantic import ValidationError

from tests.factories import assessment, finding, framework_results, governance_finding
from vendorgate.domain import (
    AIGovernanceAssessment,
    AIRiskLevel,
    ContractReview,
    Framework,
    FrameworkResult,
    PolicyReview,
    ReviewKind,
)


def test_contract_review_accepts_contract_findings() -> None:
    review = ContractReview(findings=(finding(),))

    assert review.findings[0].review is ReviewKind.CONTRACT


def test_policy_review_rejects_findings_from_another_review() -> None:
    with pytest.raises(ValidationError, match="policy review contains findings from"):
        PolicyReview(findings=(finding(),))


def test_review_without_findings_is_valid() -> None:
    assert ContractReview().findings == ()


def test_iso_result_records_vendor_certification() -> None:
    result = FrameworkResult(framework=Framework.ISO_42001, summary="ok", vendor_certified=True)

    assert result.vendor_certified is True


def test_certification_applies_only_to_iso_42001() -> None:
    with pytest.raises(ValidationError, match="only to ISO/IEC 42001"):
        FrameworkResult(framework=Framework.NIST_AI_RMF, summary="ok", vendor_certified=True)


def test_framework_result_rejects_findings_for_another_framework() -> None:
    with pytest.raises(ValidationError, match="findings for other frameworks"):
        FrameworkResult(
            framework=Framework.NIST_AI_RMF,
            summary="ok",
            findings=(governance_finding(Framework.EU_AI_ACT),),
        )


def test_assessment_needs_exactly_one_result_per_framework() -> None:
    duplicated = framework_results(Framework.EU_AI_ACT, Framework.EU_AI_ACT, Framework.ISO_42001)

    with pytest.raises(ValidationError, match="expected one result for each"):
        assessment(results=duplicated)


def test_assessment_rejects_missing_framework() -> None:
    with pytest.raises(ValidationError, match="expected one result for each"):
        assessment(results=framework_results(Framework.EU_AI_ACT, Framework.NIST_AI_RMF))


def test_assessment_collects_findings_across_frameworks() -> None:
    eu = governance_finding(Framework.EU_AI_ACT)
    nist = governance_finding(Framework.NIST_AI_RMF)
    results = (
        FrameworkResult(framework=Framework.EU_AI_ACT, summary="eu", findings=(eu,)),
        FrameworkResult(framework=Framework.NIST_AI_RMF, summary="nist", findings=(nist,)),
        FrameworkResult(framework=Framework.ISO_42001, summary="iso"),
    )

    result = assessment(ai_risk_level=AIRiskLevel.HIGH, results=results)

    assert result.findings == (eu, nist)
    assert result.result_for(Framework.ISO_42001).summary == "iso"


def test_assessment_round_trips_through_json() -> None:
    original = assessment(ai_risk_level=AIRiskLevel.NOT_AI)

    restored = AIGovernanceAssessment.model_validate_json(original.model_dump_json())

    assert restored == original
