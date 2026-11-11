"""Builders for valid domain objects; tests override only the field under test."""

from typing import Any

from vendorgate.domain import (
    AIGovernanceAssessment,
    AIRiskLevel,
    Citation,
    CitationSource,
    FindingCategory,
    Framework,
    FrameworkResult,
    ReviewFinding,
    ReviewKind,
    Severity,
)


def contract_citation(**overrides: Any) -> Citation:
    fields: dict[str, Any] = {
        "source": CitationSource.CONTRACT,
        "source_id": "contract",
        "quote": "Liability is capped at USD 100.",
        "start": 120,
        "end": 151,
    }
    return Citation(**(fields | overrides))


def finding(**overrides: Any) -> ReviewFinding:
    fields: dict[str, Any] = {
        "review": ReviewKind.CONTRACT,
        "category": FindingCategory.LIABILITY_CAP,
        "severity": Severity.HIGH,
        "summary": "Liability cap is far below twelve months of fees.",
        "citation": contract_citation(),
    }
    return ReviewFinding(**(fields | overrides))


def governance_finding(framework: Framework, **overrides: Any) -> ReviewFinding:
    fields: dict[str, Any] = {
        "review": ReviewKind.AI_GOVERNANCE,
        "category": FindingCategory.HUMAN_OVERSIGHT,
        "framework": framework,
        "citation": Citation(source=CitationSource.FRAMEWORK, source_id=f"{framework}:oversight"),
    }
    return finding(**(fields | overrides))


def framework_results(*frameworks: Framework) -> tuple[FrameworkResult, ...]:
    return tuple(FrameworkResult(framework=f, summary=f"{f} assessed.") for f in frameworks)


def assessment(**overrides: Any) -> AIGovernanceAssessment:
    fields: dict[str, Any] = {
        "ai_risk_level": AIRiskLevel.MINIMAL,
        "results": framework_results(*Framework),
    }
    return AIGovernanceAssessment(**(fields | overrides))
