"""What one step of a review spent on the LLM, and how long it took."""

from pydantic import Field

from vendorgate.domain.base import DomainModel

MAX_TOKENS_PER_STEP = 10_000_000


class LLMUsage(DomainModel):
    """Calls, tokens and wall-clock time of one step. `step` is a graph node name.

    Agents report calls and tokens; the orchestrator adds `step` and
    `duration_s`, which it measures around the call.
    """

    step: str = Field(min_length=1, max_length=50)
    model: str = Field(min_length=1, max_length=100)
    llm_calls: int = Field(ge=0, le=100)
    input_tokens: int = Field(ge=0, le=MAX_TOKENS_PER_STEP)
    output_tokens: int = Field(ge=0, le=MAX_TOKENS_PER_STEP)
    duration_s: float = Field(ge=0)
