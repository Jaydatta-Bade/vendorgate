"""A single cited finding produced by a specialist review."""

from typing import Self

from pydantic import Field, model_validator

from vendorgate.domain.base import DomainModel
from vendorgate.domain.enums import (
    CitationSource,
    FindingCategory,
    Framework,
    ReviewKind,
    Severity,
)

MAX_QUOTE_CHARS = 2_000
MAX_SUMMARY_CHARS = 1_000


class Citation(DomainModel):
    """Evidence behind a finding.

    Quotes must be verbatim from the source document. Only framework citations
    may omit the quote, because the packs are paraphrased and the reference
    (`source_id`) is the evidence. Character offsets apply to contracts only,
    where ClauseLens can verify them.
    """

    source: CitationSource
    source_id: str = Field(min_length=1, max_length=200)
    quote: str | None = Field(default=None, min_length=1, max_length=MAX_QUOTE_CHARS)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check_evidence(self) -> Self:
        if self.quote is None and self.source is not CitationSource.FRAMEWORK:
            raise ValueError(f"a {self.source} citation needs a verbatim quote")
        if self.start is None and self.end is None:
            return self
        if self.source is not CitationSource.CONTRACT:
            raise ValueError("only contract citations carry character offsets")
        if self.start is None or self.end is None or self.end <= self.start:
            raise ValueError("a contract span needs both offsets with start < end")
        return self


class ReviewFinding(DomainModel):
    """One issue raised by a specialist, with the evidence for it.

    AI governance findings name the framework they assess against; findings
    from the other reviews must not.
    """

    review: ReviewKind
    category: FindingCategory
    severity: Severity
    summary: str = Field(min_length=1, max_length=MAX_SUMMARY_CHARS)
    citation: Citation
    framework: Framework | None = None

    @model_validator(mode="after")
    def _check_framework(self) -> Self:
        is_governance = self.review is ReviewKind.AI_GOVERNANCE
        if is_governance and self.framework is None:
            raise ValueError("an AI governance finding must name its framework")
        if not is_governance and self.framework is not None:
            raise ValueError(f"a {self.review} finding cannot name a framework")
        return self
