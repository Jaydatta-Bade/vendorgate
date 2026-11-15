"""One structured Claude call, shared by the orchestrator's parser and the agents (ADR-0010).

Every failure mode (API error, refusal, truncation, schema violation) becomes
`LLMCallError`, so callers handle one exception and record a failed step.
"""

from dataclasses import dataclass
from typing import Self

import anthropic
from pydantic import BaseModel, ValidationError

from vendorgate.common.config import Effort, Settings


class LLMCallError(Exception):
    """The model call failed, was refused, or returned unusable output."""


@dataclass(frozen=True, slots=True)
class StructuredResult[T: BaseModel]:
    """Validated output plus the tokens it cost, for budgets and cost tracking."""

    output: T
    input_tokens: int
    output_tokens: int


class StructuredLLM:
    """Calls Claude with a Pydantic output schema. No sampling parameters are sent."""

    def __init__(
        self, client: anthropic.AsyncAnthropic, *, model: str, effort: Effort, max_tokens: int
    ) -> None:
        self._client = client
        self.model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build from settings.

        Raises:
            ValueError: if `VENDORGATE_LLM_MODEL` is not set.
        """
        if settings.llm_model is None:
            raise ValueError("VENDORGATE_LLM_MODEL must be set")
        api_key = settings.anthropic_api_key
        client = anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value() if api_key else None,
            timeout=settings.llm_timeout_s,
            # Spans for each call, with token counts but never prompt or reply
            # text (they hold vendor documents). Trace context stays inside
            # VendorGate rather than going to the API (ADR-0016).
            open_telemetry={
                "propagation": False,
                "traces": {"enabled": settings.otel_enabled, "content_mode": "metadata_only"},
            },
        )
        return cls(
            client,
            model=settings.llm_model,
            effort=settings.llm_effort,
            max_tokens=settings.llm_max_tokens,
        )

    async def call[T: BaseModel](
        self, *, system: str, user: str, output: type[T]
    ) -> StructuredResult[T]:
        """Send one message and validate the reply against `output`.

        Raises:
            LLMCallError: on any failure.
        """
        try:
            response = await self._client.messages.parse(
                model=self.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output,
                output_config={"effort": self._effort},
            )
        except anthropic.APIError as exc:
            raise LLMCallError(f"{type(exc).__name__}: {exc}") from exc
        except ValidationError as exc:
            raise LLMCallError(f"output failed schema validation: {exc}") from exc

        if response.stop_reason != "end_turn":
            raise LLMCallError(f"model stopped with {response.stop_reason!r}")
        if response.parsed_output is None:
            raise LLMCallError("model returned no structured output")
        return StructuredResult(
            output=response.parsed_output,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
