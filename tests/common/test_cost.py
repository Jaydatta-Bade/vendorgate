import pytest

from vendorgate.common.config import Settings
from vendorgate.common.cost import ModelPrice, total_cost_usd, usage_cost_usd
from vendorgate.domain import LLMUsage

PRICES = {"model-a": ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=5.0)}


def usage(
    model: str = "model-a", *, input_tokens: int = 2_000, output_tokens: int = 400
) -> LLMUsage:
    return LLMUsage(
        step="contract_review",
        model=model,
        llm_calls=1,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_s=1.0,
    )


def test_cost_is_tokens_times_price_per_million() -> None:
    assert usage_cost_usd(usage(), PRICES) == pytest.approx(0.004)


def test_a_model_without_a_price_has_no_cost_rather_than_zero() -> None:
    assert usage_cost_usd(usage("model-b"), PRICES) is None
    assert total_cost_usd([usage(), usage("model-b")], PRICES) is None


def test_total_adds_up_steps() -> None:
    assert total_cost_usd([usage(), usage(output_tokens=0)], PRICES) == pytest.approx(0.006)
    assert total_cost_usd([], PRICES) == 0


@pytest.mark.usefixtures("isolated_env")
def test_prices_can_be_replaced_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "VENDORGATE_LLM_PRICES",
        '{"model-c": {"input_usd_per_mtok": 0.5, "output_usd_per_mtok": 2}}',
    )
    settings = Settings(database_url="postgresql://u:p@localhost/db")  # type: ignore[arg-type]

    assert set(settings.llm_prices) == {"model-c"}
    assert settings.llm_prices["model-c"].output_usd_per_mtok == 2
