"""AnthropicRequestParser against the real SDK over a mocked HTTP transport."""

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from tests.factories import vendor_request
from vendorgate.common.config import Settings
from vendorgate.domain import AffectedGroup
from vendorgate.llm import StructuredLLM
from vendorgate.orchestrator.parsing import AnthropicRequestParser, RequestParseError

MODEL = "claude-test-model"

type Handler = Callable[[httpx2.Request], httpx2.Response]
PARSED = {
    "summary": "Kanban boards for the internal tools team.",
    "affected_groups": ["employees"],
    "automated_decisions_about_people": False,
    "open_questions": [],
}


def message(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def parser_for(handler: Handler) -> AnthropicRequestParser:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    llm = StructuredLLM(client, model=MODEL, effort="low", max_tokens=1024)
    return AnthropicRequestParser(llm, system_prompt="Extract.")


def replying(
    body: dict[str, Any], status: int = 200
) -> Callable[[httpx2.Request], httpx2.Response]:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json=body)

    return handler


async def test_returns_validated_parse_and_fences_the_request() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=message(json.dumps(PARSED)))

    result = await parser_for(handler).parse(vendor_request())

    assert result.parsed.affected_groups == (AffectedGroup.EMPLOYEES,)
    assert result.usage is not None
    assert (result.usage.step, result.usage.model, result.usage.llm_calls) == (
        "parse_request",
        MODEL,
        1,
    )
    assert (result.usage.input_tokens, result.usage.output_tokens) == (10, 10)
    body = sent[0]
    assert body["model"] == MODEL
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in body
    user_text = body["messages"][0]["content"]
    assert user_text.startswith("<untrusted-")
    assert "requester" not in user_text  # identity is not sent to the model


async def test_refusal_is_a_parse_error() -> None:
    parser = parser_for(replying(message("", stop_reason="refusal")))

    with pytest.raises(RequestParseError, match="refusal"):
        await parser.parse(vendor_request())


async def test_schema_violation_is_a_parse_error() -> None:
    parser = parser_for(replying(message(json.dumps({"summary": "x"}))))

    with pytest.raises(RequestParseError, match="schema validation"):
        await parser.parse(vendor_request())


async def test_api_error_is_a_parse_error() -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    parser = parser_for(replying(error, status=529))

    with pytest.raises(RequestParseError, match="busy"):
        await parser.parse(vendor_request())


@pytest.mark.usefixtures("isolated_env")
def test_from_settings_requires_a_model() -> None:
    settings = Settings(database_url="postgresql://u:p@localhost/db")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="VENDORGATE_LLM_MODEL"):
        AnthropicRequestParser.from_settings(settings)


@pytest.mark.usefixtures("isolated_env")
def test_from_settings_builds_a_parser_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    settings = Settings(
        database_url="postgresql://u:p@localhost/db",  # type: ignore[arg-type]
        llm_model=MODEL,
    )

    assert isinstance(AnthropicRequestParser.from_settings(settings), AnthropicRequestParser)


async def test_empty_reply_is_a_parse_error() -> None:
    parser = parser_for(replying(message("")))

    with pytest.raises(RequestParseError, match="no structured output"):
        await parser.parse(vendor_request())


@pytest.mark.usefixtures("isolated_env")
def test_llm_client_traces_without_content_or_outbound_trace_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    # The environment can switch content capture on; settings must win.
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE", "content")
    settings = Settings(
        database_url="postgresql://u:p@localhost/db",  # type: ignore[arg-type]
        llm_model=MODEL,
    )

    options = StructuredLLM.from_settings(settings)._client.open_telemetry

    assert options["propagation"] is False
    assert options["traces"]["content_mode"] == "metadata_only"
