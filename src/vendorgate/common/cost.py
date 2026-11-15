"""Turns LLM token counts into US dollars, using the price table in settings."""

from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field

from vendorgate.domain import LLMUsage

_PER_MILLION = 1_000_000


class ModelPrice(BaseModel):
    """List price of one model, in USD per million tokens."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input_usd_per_mtok: float = Field(ge=0)
    output_usd_per_mtok: float = Field(ge=0)


def usage_cost_usd(usage: LLMUsage, prices: Mapping[str, ModelPrice]) -> float | None:
    """Cost of one step, or None when its model has no price.

    An unknown model is never priced at zero: a missing cost is visible,
    a wrong one is not.
    """
    price = prices.get(usage.model)
    if price is None:
        return None
    return (
        usage.input_tokens * price.input_usd_per_mtok
        + usage.output_tokens * price.output_usd_per_mtok
    ) / _PER_MILLION


def total_cost_usd(usages: Iterable[LLMUsage], prices: Mapping[str, ModelPrice]) -> float | None:
    """Cost of all steps, or None if any step could not be priced."""
    total = 0.0
    for usage in usages:
        cost = usage_cost_usd(usage, prices)
        if cost is None:
            return None
        total += cost
    return total
