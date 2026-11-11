"""Structured results returned by the three specialist reviews."""

from typing import ClassVar, Self

from pydantic import Field, model_validator

from vendorgate.domain.base import DomainModel
from vendorgate.domain.enums import AIRiskLevel, Framework, ReviewKind
from vendorgate.domain.findings import ReviewFinding


class _SpecialistReview(DomainModel):
    """Findings from one specialist; every finding must come from that review."""

    kind: ClassVar[ReviewKind]

    findings: tuple[ReviewFinding, ...] = ()

    @model_validator(mode="after")
    def _check_review_kind(self) -> Self:
        foreign = {f.review for f in self.findings if f.review is not self.kind}
        if foreign:
            raise ValueError(f"{self.kind} review contains findings from {sorted(foreign)}")
        return self


class ContractReview(_SpecialistReview):
    """Contract Risk agent output."""

    kind = ReviewKind.CONTRACT


class PolicyReview(_SpecialistReview):
    """Policy & Security agent output."""

    kind = ReviewKind.POLICY


class FrameworkResult(DomainModel):
    """Assessment of the vendor against one AI governance framework.

    `vendor_certified` is set only for ISO/IEC 42001, which vendors can be
    certified against.
    """

    framework: Framework
    summary: str = Field(min_length=1, max_length=2_000)
    findings: tuple[ReviewFinding, ...] = ()
    vendor_certified: bool | None = None

    @model_validator(mode="after")
    def _check_framework_fields(self) -> Self:
        if self.vendor_certified is not None and self.framework is not Framework.ISO_42001:
            raise ValueError("vendor_certified applies only to ISO/IEC 42001")
        mismatched = [f for f in self.findings if f.framework is not self.framework]
        if mismatched:
            raise ValueError(f"{self.framework} result contains findings for other frameworks")
        return self


class AIGovernanceAssessment(DomainModel):
    """AI Governance agent output: exactly one result per framework (ADR-0006).

    `ai_risk_level` is the EU AI Act class of the tool as the requester would
    use it; `not_ai` means it is not an AI system at all.
    """

    ai_risk_level: AIRiskLevel
    results: tuple[FrameworkResult, ...]

    @model_validator(mode="after")
    def _check_one_result_per_framework(self) -> Self:
        assessed = [r.framework for r in self.results]
        if sorted(assessed) != sorted(Framework):
            raise ValueError(
                f"expected one result for each of {sorted(Framework)}, got {sorted(assessed)}"
            )
        return self

    def result_for(self, framework: Framework) -> FrameworkResult:
        """Return the result for `framework`."""
        return next(r for r in self.results if r.framework is framework)

    @property
    def findings(self) -> tuple[ReviewFinding, ...]:
        """All findings across frameworks."""
        return tuple(f for r in self.results for f in r.findings)
