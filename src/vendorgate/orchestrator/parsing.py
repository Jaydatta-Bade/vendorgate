"""The single structured LLM call that reads a request's free text."""

from typing import Protocol, Self

import anthropic
from pydantic import ValidationError

from vendorgate.common.config import Effort, Settings
from vendorgate.domain import ParsedRequest, VendorRequest
from vendorgate.guardrails import fence_untrusted
from vendorgate.prompts import load_prompt

PROMPT_COMPONENT = "parse_request"
_REQUEST_FIELDS = {
    "vendor_name",
    "product_name",
    "vendor_url",
    "use_case",
    "data_categories",
    "declares_ai_use",
    "user_count",
}


class RequestParseError(Exception):
    """The model call failed, was refused, or returned unusable output."""


class RequestParser(Protocol):
    """Turns a vendor request into a `ParsedRequest`."""

    async def parse(self, request: VendorRequest) -> ParsedRequest:
        """Return the structured reading of `request`.

        Raises:
            RequestParseError: on any failure; callers treat it as a failed step.
        """
        ...


class AnthropicRequestParser:
    """`RequestParser` backed by Claude structured outputs (ADR-0010).

    No sampling parameters are sent: current models reject them, and the
    tier never depends on this call anyway (ADR-0002).
    """

    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        *,
        model: str,
        effort: Effort,
        max_tokens: int,
        system_prompt: str,
    ) -> None:
        self._client = client
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._system_prompt = system_prompt

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build a parser from settings.

        Raises:
            ValueError: if `VENDORGATE_LLM_MODEL` is not set.
        """
        if settings.llm_model is None:
            raise ValueError("VENDORGATE_LLM_MODEL must be set to run the orchestrator")
        api_key = settings.anthropic_api_key
        client = anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value() if api_key else None,
            timeout=settings.llm_timeout_s,
        )
        return cls(
            client,
            model=settings.llm_model,
            effort=settings.llm_effort,
            max_tokens=settings.llm_max_tokens,
            system_prompt=load_prompt(PROMPT_COMPONENT, settings.parse_prompt_version),
        )

    async def parse(self, request: VendorRequest) -> ParsedRequest:
        """Call the model once and validate its output against `ParsedRequest`."""
        fenced = fence_untrusted(
            request.model_dump_json(include=_REQUEST_FIELDS, indent=2), label="vendor_request"
        )
        try:
            response = await self._client.messages.parse(
                model=self._model,
                max_tokens=self._max_tokens,
                system=self._system_prompt,
                messages=[{"role": "user", "content": fenced}],
                output_format=ParsedRequest,
                output_config={"effort": self._effort},
            )
        except anthropic.APIError as exc:
            raise RequestParseError(f"{type(exc).__name__}: {exc}") from exc
        except ValidationError as exc:
            raise RequestParseError(f"output failed schema validation: {exc}") from exc

        if response.stop_reason != "end_turn":
            raise RequestParseError(f"model stopped with {response.stop_reason!r}")
        if response.parsed_output is None:
            raise RequestParseError("model returned no structured output")
        return response.parsed_output
