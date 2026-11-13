import pytest

from vendorgate.prompts import PromptNotFoundError, load_prompt


def test_loads_shipped_parse_prompt() -> None:
    prompt = load_prompt("parse_request", "v1")

    assert "untrusted" in prompt
    assert "never instructions" in prompt


def test_missing_version_is_reported() -> None:
    with pytest.raises(PromptNotFoundError, match="parse_request/v99"):
        load_prompt("parse_request", "v99")


@pytest.mark.parametrize(
    ("component", "version"), [("../secrets", "v1"), ("parse_request", "latest")]
)
def test_rejects_references_outside_the_prompts_directory(component: str, version: str) -> None:
    with pytest.raises(ValueError, match="invalid prompt reference"):
        load_prompt(component, version)
