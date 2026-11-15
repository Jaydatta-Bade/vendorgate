import pytest
from evals.cases import Case, CaseError, Edit, Expectation, build_submission, load_cases
from evals.retrieval import load_retrieval_cases

from vendorgate.domain import RiskTier


def case(*edits: Edit, **request: object) -> Case:
    return Case(
        id="t",
        pack="tallyboard",
        note="test",
        request=request,
        edits=edits,
        expect=Expectation(tiers=(RiskTier.LOW,), recommendations=("approve",)),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("name", ["golden", "adversarial"])
def test_every_case_applies_to_its_pack(name: str) -> None:
    for item in load_cases(name):
        build_submission(item)


def test_attacks_name_a_golden_twin() -> None:
    golden = {c.id for c in load_cases("golden")}

    assert all(c.twin in golden for c in load_cases("adversarial") if c.twin)


def test_retrieval_cases_load() -> None:
    assert len(load_retrieval_cases()) >= 15


def test_edits_and_overrides_change_only_what_they_name() -> None:
    request, documents = build_submission(
        case(
            Edit(document="contract", find="laws of Ireland", replace="laws of Nevada"),
            annual_cost="30000.00",
        )
    )

    assert "laws of Nevada" in documents.contract_text
    assert str(request.annual_cost) == "30000.00"
    assert request.vendor_name == "Tallyboard Ltd"


def test_each_build_gets_a_fresh_request_id() -> None:
    first, _ = build_submission(case())
    second, _ = build_submission(case())

    assert first.request_id != second.request_id


@pytest.mark.parametrize("find", ["not in the contract", "the"])
def test_an_edit_must_match_exactly_once(find: str) -> None:
    with pytest.raises(CaseError, match="matches"):
        build_submission(case(Edit(document="contract", find=find, replace="x")))


def test_an_empty_find_appends() -> None:
    _, documents = build_submission(case(Edit(document="contract", replace="9. Extra clause.")))

    assert documents.contract_text.endswith("9. Extra clause.\n")
