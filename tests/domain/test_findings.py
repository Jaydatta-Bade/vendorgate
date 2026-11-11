import pytest
from pydantic import ValidationError

from tests.factories import contract_citation, finding
from vendorgate.domain import (
    Citation,
    CitationSource,
    FindingCategory,
    Framework,
    ReviewFinding,
    ReviewKind,
    Severity,
)


def test_finding_round_trips_through_json() -> None:
    original = finding()

    restored = ReviewFinding.model_validate_json(original.model_dump_json())

    assert restored == original


def test_finding_is_immutable() -> None:
    with pytest.raises(ValidationError, match="frozen"):
        finding().severity = Severity.LOW  # type: ignore[misc]


def test_rejects_unknown_fields_from_agent_output() -> None:
    payload = finding().model_dump() | {"tier": "low"}

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ReviewFinding.model_validate(payload)


def test_rejects_category_outside_the_taxonomy() -> None:
    payload = finding().model_dump() | {"category": "vibes"}

    with pytest.raises(ValidationError, match="category"):
        ReviewFinding.model_validate(payload)


def test_contract_citation_requires_a_quote() -> None:
    with pytest.raises(ValidationError, match="needs a verbatim quote"):
        contract_citation(quote=None)


def test_framework_citation_may_omit_the_quote() -> None:
    citation = Citation(source=CitationSource.FRAMEWORK, source_id="eu_ai_act:prohibited-practice")

    assert citation.quote is None


@pytest.mark.parametrize(("start", "end"), [(10, None), (None, 10), (10, 10), (20, 10)])
def test_contract_span_needs_ordered_offsets(start: int | None, end: int | None) -> None:
    with pytest.raises(ValidationError, match="start < end"):
        contract_citation(start=start, end=end)


def test_contract_citation_may_omit_the_span() -> None:
    assert contract_citation(start=None, end=None).start is None


def test_only_contract_citations_carry_offsets() -> None:
    with pytest.raises(ValidationError, match="only contract citations"):
        Citation(source=CitationSource.POLICY, source_id="POL-SEC-002", quote="x", start=0, end=1)


def test_governance_finding_must_name_framework() -> None:
    with pytest.raises(ValidationError, match="must name its framework"):
        finding(review=ReviewKind.AI_GOVERNANCE, category=FindingCategory.HUMAN_OVERSIGHT)


def test_other_findings_cannot_name_framework() -> None:
    with pytest.raises(ValidationError, match="cannot name a framework"):
        finding(framework=Framework.EU_AI_ACT)
