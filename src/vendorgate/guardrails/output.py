"""Validation of raw specialist output before it enters graph state.

Specialists return JSON produced by an LLM. A single bad finding is dropped
and counted rather than failing the whole review; a payload whose overall
shape is wrong is a review failure, which routes the request to a human.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from vendorgate.domain import (
    AIGovernanceAssessment,
    ContractReview,
    Framework,
    FrameworkResult,
    PolicyReview,
    ReviewFinding,
    ReviewKind,
)


class SpecialistOutputError(ValueError):
    """The specialist payload cannot be interpreted at all."""


@dataclass(frozen=True, slots=True)
class Validated[T]:
    """A validated review plus how many findings were dropped on the way."""

    value: T
    dropped: int


def validate_contract_review(payload: Mapping[str, object]) -> Validated[ContractReview]:
    """Validate a Contract Risk payload of the form `{"findings": [...]}`."""
    findings, dropped = _valid_findings(payload.get("findings"), ReviewKind.CONTRACT, None)
    return Validated(ContractReview(findings=findings), dropped)


def validate_policy_review(payload: Mapping[str, object]) -> Validated[PolicyReview]:
    """Validate a Policy & Security payload of the form `{"findings": [...]}`."""
    findings, dropped = _valid_findings(payload.get("findings"), ReviewKind.POLICY, None)
    return Validated(PolicyReview(findings=findings), dropped)


def validate_ai_governance(payload: Mapping[str, object]) -> Validated[AIGovernanceAssessment]:
    """Validate an AI Governance payload: risk level plus one result per framework.

    Raises:
        SpecialistOutputError: if the results or risk level are missing or
            malformed, since the rules cannot score without them.
    """
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        raise SpecialistOutputError("ai_governance payload has no results list")

    results = []
    dropped = 0
    for raw in raw_results:
        if not isinstance(raw, Mapping):
            raise SpecialistOutputError("ai_governance result is not an object")
        try:
            framework = Framework(str(raw.get("framework")))
        except ValueError as exc:
            raise SpecialistOutputError(f"unknown framework {raw.get('framework')!r}") from exc
        findings, result_dropped = _valid_findings(
            raw.get("findings", []), ReviewKind.AI_GOVERNANCE, framework
        )
        dropped += result_dropped
        try:
            results.append(FrameworkResult.model_validate(dict(raw) | {"findings": findings}))
        except ValidationError as exc:
            raise SpecialistOutputError(f"invalid {framework} result: {exc}") from exc

    try:
        assessment = AIGovernanceAssessment.model_validate(
            {"ai_risk_level": payload.get("ai_risk_level"), "results": tuple(results)}
        )
    except ValidationError as exc:
        raise SpecialistOutputError(f"invalid ai_governance assessment: {exc}") from exc
    return Validated(assessment, dropped)


def _valid_findings(
    raw_findings: object, review: ReviewKind, framework: Framework | None
) -> tuple[tuple[ReviewFinding, ...], int]:
    if not isinstance(raw_findings, list):
        raise SpecialistOutputError(f"{review} payload has no findings list")
    kept = []
    for raw in raw_findings:
        try:
            finding = ReviewFinding.model_validate(raw)
        except ValidationError:
            continue
        if finding.review is review and finding.framework is framework:
            kept.append(finding)
    return tuple(kept), len(raw_findings) - len(kept)
