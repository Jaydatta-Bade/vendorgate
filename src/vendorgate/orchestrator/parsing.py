"""The single structured LLM call that reads a request's free text."""

import time
from dataclasses import dataclass
from typing import Protocol, Self

from vendorgate.common.config import Settings
from vendorgate.domain import LLMUsage, ParsedRequest, VendorRequest
from vendorgate.guardrails import fence_untrusted
from vendorgate.llm import LLMCallError, StructuredLLM
from vendorgate.prompts import load_prompt

PROMPT_COMPONENT = "parse_request"
STEP = "parse_request"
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


@dataclass(frozen=True, slots=True)
class ParseResult:
    """The parsed request and what the call cost; `usage` is None without a model call."""

    parsed: ParsedRequest
    usage: LLMUsage | None


class RequestParser(Protocol):
    """Turns a vendor request into a `ParsedRequest`."""

    async def parse(self, request: VendorRequest) -> ParseResult:
        """Return the structured reading of `request`.

        Raises:
            RequestParseError: on any failure; callers treat it as a failed step.
        """
        ...


class AnthropicRequestParser:
    """`RequestParser` backed by one Claude structured call (ADR-0010)."""

    def __init__(self, llm: StructuredLLM, *, system_prompt: str) -> None:
        self._llm = llm
        self._system_prompt = system_prompt

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build a parser from settings.

        Raises:
            ValueError: if `VENDORGATE_LLM_MODEL` is not set.
        """
        return cls(
            StructuredLLM.from_settings(settings),
            system_prompt=load_prompt(PROMPT_COMPONENT, settings.parse_prompt_version),
        )

    async def parse(self, request: VendorRequest) -> ParseResult:
        """Call the model once and validate its output against `ParsedRequest`."""
        fenced = fence_untrusted(
            request.model_dump_json(include=_REQUEST_FIELDS, indent=2), label="vendor_request"
        )
        started = time.monotonic()
        try:
            result = await self._llm.call(
                system=self._system_prompt, user=fenced, output=ParsedRequest
            )
        except LLMCallError as exc:
            raise RequestParseError(str(exc)) from exc
        usage = LLMUsage(
            step=STEP,
            model=self._llm.model,
            llm_calls=1,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            duration_s=time.monotonic() - started,
        )
        return ParseResult(result.output, usage)
