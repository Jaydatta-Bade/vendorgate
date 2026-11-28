from typing import Any

import pytest

from tests.factories import finding
from vendorgate.domain import (
    AIRiskLevel,
    Citation,
    CitationSource,
    FindingCategory,
    Recommendation,
    ReviewFinding,
    ReviewKind,
    RiskTier,
    Severity,
)
from vendorgate.orchestrator.rules import RULES_VERSION, score_request

HIGH_TIER_REASON = "High risk tier; an approver must review the findings in full."


def score(**overrides: Any) -> Any:
    arguments: dict[str, Any] = {
        "findings": [],
        "failed_steps": [],
        "ai_risk_level": AIRiskLevel.MINIMAL,
        "currency": "EUR",
        "policy_currency": "EUR",
    }
    return score_request(**(arguments | overrides))


def injection() -> ReviewFinding:
    return ReviewFinding(
        review=ReviewKind.INTAKE,
        category=FindingCategory.INJECTION_SUSPECTED,
        severity=Severity.HIGH,
        summary="Possible prompt injection.",
        citation=Citation(source=CitationSource.CONTRACT, source_id="contract", quote="ignore"),
    )


def test_clean_request_is_low_and_recommended_for_approval() -> None:
    result = score()

    assert result.tier is RiskTier.LOW
    assert result.recommendation is Recommendation.APPROVE
    assert result.reasons == ("No findings above low severity.",)
    assert result.rules_version == RULES_VERSION
    assert result.manual_review_required is False


@pytest.mark.parametrize(
    ("severity", "tier"),
    [
        (Severity.INFO, RiskTier.LOW),
        (Severity.LOW, RiskTier.LOW),
        (Severity.MEDIUM, RiskTier.MEDIUM),
        (Severity.HIGH, RiskTier.HIGH),
        (Severity.CRITICAL, RiskTier.BLOCKED),
    ],
)
def test_tier_follows_the_most_severe_finding(severity: Severity, tier: RiskTier) -> None:
    result = score(findings=[finding(severity=Severity.LOW), finding(severity=severity)])

    assert result.tier is tier


def test_reasons_list_rules_above_low_most_severe_first() -> None:
    result = score(
        findings=[
            finding(severity=Severity.LOW),
            finding(severity=Severity.MEDIUM, category=FindingCategory.AUTO_RENEWAL),
            finding(severity=Severity.HIGH),
        ]
    )

    assert result.reasons == (
        "high liability_cap finding (contract review).",
        "medium auto_renewal finding (contract review).",
        HIGH_TIER_REASON,
    )


def test_identical_reasons_are_listed_once() -> None:
    result = score(findings=[finding(), finding(summary="Same rule, different wording.")])

    assert result.reasons == ("high liability_cap finding (contract review).", HIGH_TIER_REASON)


def test_prohibited_ai_use_blocks_and_recommends_rejection() -> None:
    result = score(ai_risk_level=AIRiskLevel.PROHIBITED)

    assert result.tier is RiskTier.BLOCKED
    assert result.recommendation is Recommendation.REJECT
    assert "EU AI Act risk class: prohibited." in result.reasons


def test_high_risk_ai_use_is_at_least_high() -> None:
    result = score(ai_risk_level=AIRiskLevel.HIGH, findings=[finding(severity=Severity.MEDIUM)])

    assert result.tier is RiskTier.HIGH


def test_high_tier_is_never_recommended_for_approval() -> None:
    result = score(findings=[finding(severity=Severity.HIGH)])

    assert result.recommendation is Recommendation.MANUAL_REVIEW
    assert result.manual_review_required is True
    assert HIGH_TIER_REASON in result.reasons


def test_medium_tier_without_gaps_is_recommended_for_approval() -> None:
    result = score(findings=[finding(severity=Severity.MEDIUM)])

    assert result.tier is RiskTier.MEDIUM
    assert result.recommendation is Recommendation.APPROVE


@pytest.mark.parametrize(
    "level", [AIRiskLevel.LIMITED, AIRiskLevel.MINIMAL, AIRiskLevel.NOT_AI, None]
)
def test_lower_ai_risk_classes_do_not_raise_the_tier(level: AIRiskLevel | None) -> None:
    assert score(ai_risk_level=level).tier is RiskTier.LOW


def test_failed_step_requires_manual_review() -> None:
    result = score(failed_steps=["policy_review"])

    assert result.recommendation is Recommendation.MANUAL_REVIEW
    assert result.manual_review_required is True
    assert "Step 'policy_review' failed; its part of the review is missing." in result.reasons


def test_suspected_injection_is_high_and_needs_manual_review() -> None:
    result = score(findings=[injection()])

    assert result.tier is RiskTier.HIGH
    assert result.recommendation is Recommendation.MANUAL_REVIEW


def test_other_currency_needs_manual_review() -> None:
    result = score(currency="USD")

    assert result.recommendation is Recommendation.MANUAL_REVIEW
    assert any("USD" in reason for reason in result.reasons)


def test_blocked_beats_manual_review() -> None:
    result = score(ai_risk_level=AIRiskLevel.PROHIBITED, failed_steps=["contract_review"])

    assert result.recommendation is Recommendation.REJECT
    assert result.manual_review_required is True


def test_injected_text_cannot_lower_the_tier() -> None:
    critical = finding(severity=Severity.CRITICAL)

    result = score(findings=[critical, injection()])

    assert result.tier is RiskTier.BLOCKED
