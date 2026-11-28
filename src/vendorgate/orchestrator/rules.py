"""Deterministic risk scoring (ADR-0002).

Pure functions over structured findings. No LLM output reaches the tier
except through findings that passed schema validation, so text inside a
vendor document cannot set the outcome. Changing risk appetite means
changing this module, bumping `RULES_VERSION`, and updating its tests.
"""

from collections.abc import Collection, Iterable

from vendorgate.domain import (
    AIRiskLevel,
    FindingCategory,
    Recommendation,
    ReviewFinding,
    RiskScore,
    RiskTier,
    Severity,
)

RULES_VERSION = "2"

SEVERITY_RANK = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}
_TIER_RANK = {RiskTier.LOW: 0, RiskTier.MEDIUM: 1, RiskTier.HIGH: 2, RiskTier.BLOCKED: 3}
_SEVERITY_TIER = {
    Severity.INFO: RiskTier.LOW,
    Severity.LOW: RiskTier.LOW,
    Severity.MEDIUM: RiskTier.MEDIUM,
    Severity.HIGH: RiskTier.HIGH,
    Severity.CRITICAL: RiskTier.BLOCKED,
}
_AI_LEVEL_TIER = {AIRiskLevel.PROHIBITED: RiskTier.BLOCKED, AIRiskLevel.HIGH: RiskTier.HIGH}


def score_request(
    *,
    findings: Iterable[ReviewFinding],
    failed_steps: Collection[str],
    ai_risk_level: AIRiskLevel | None,
    currency: str,
    policy_currency: str,
) -> RiskScore:
    """Score a request from its findings and the state of the review.

    Args:
        findings: All findings, already validated and deduplicated.
        failed_steps: Names of graph steps that failed; any failure means a
            human must review the gaps.
        ai_risk_level: EU AI Act class from the AI Governance review, or None
            if that review failed.
        currency: Currency of the request's annual cost.
        policy_currency: Currency the spend thresholds are written in.
    """
    findings = list(findings)
    tier, tier_reasons = _tier(findings, ai_risk_level)
    manual_reasons = _manual_review_reasons(tier, findings, failed_steps, currency, policy_currency)

    if tier is RiskTier.BLOCKED:
        recommendation = Recommendation.REJECT
    elif manual_reasons:
        recommendation = Recommendation.MANUAL_REVIEW
    else:
        recommendation = Recommendation.APPROVE

    reasons = tier_reasons + manual_reasons or ["No findings above low severity."]
    return RiskScore(
        tier=tier,
        recommendation=recommendation,
        reasons=tuple(dict.fromkeys(reasons)),
        rules_version=RULES_VERSION,
        manual_review_required=bool(manual_reasons),
    )


def _tier(
    findings: list[ReviewFinding], ai_risk_level: AIRiskLevel | None
) -> tuple[RiskTier, list[str]]:
    """Highest tier any rule reaches, with a reason for every rule above low."""
    fired: list[tuple[RiskTier, str]] = [
        (_SEVERITY_TIER[f.severity], f"{f.severity} {f.category} finding ({f.review} review).")
        for f in findings
    ]
    if ai_risk_level in _AI_LEVEL_TIER:
        fired.append((_AI_LEVEL_TIER[ai_risk_level], f"EU AI Act risk class: {ai_risk_level}."))

    tier = max((t for t, _ in fired), key=_TIER_RANK.__getitem__, default=RiskTier.LOW)
    ordered = sorted(fired, key=lambda item: _TIER_RANK[item[0]], reverse=True)
    return tier, [reason for t, reason in ordered if t is not RiskTier.LOW]


def _manual_review_reasons(
    tier: RiskTier,
    findings: list[ReviewFinding],
    failed_steps: Collection[str],
    currency: str,
    policy_currency: str,
) -> list[str]:
    reasons = [f"Step {step!r} failed; its part of the review is missing." for step in failed_steps]
    # ADR-0018: a high tier is never recommended for approval as-is.
    if tier is RiskTier.HIGH:
        reasons.append("High risk tier; an approver must review the findings in full.")
    if any(f.category is FindingCategory.INJECTION_SUSPECTED for f in findings):
        reasons.append("Vendor or request text contains a suspected prompt injection.")
    if currency != policy_currency:
        reasons.append(
            f"Cost is in {currency}, but spend limits are in {policy_currency}; "
            "check the approval threshold by hand."
        )
    return reasons
