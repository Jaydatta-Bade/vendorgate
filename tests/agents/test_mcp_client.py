import pytest

from tests.agents.fake_clauselens import URL, running_clauselens
from vendorgate.agents.common.mcp import USER_HEADER, MCPToolClient, ToolCallError
from vendorgate.agents.contract.clauselens import ALLOWED_TOOLS, ClauseLens, Span

TEXT = "1. Term. Twelve months, renewing every year.\n\n2. Liability is capped at fees paid."


def client(transport: object = None, **overrides: object) -> MCPToolClient:
    options: dict[str, object] = {
        "allowed_tools": ALLOWED_TOOLS,
        "timeout_s": 5,
        "max_argument_chars": 10_000,
        "transport": transport,
    }
    return MCPToolClient(URL, **(options | overrides))  # type: ignore[arg-type]


async def test_tools_off_the_allowlist_are_refused_before_any_request() -> None:
    with pytest.raises(ToolCallError, match="'fetch_document' is not allowed"):
        await client().call("fetch_document", {"url": "http://internal"}, user="mira")


async def test_oversized_arguments_are_refused() -> None:
    with pytest.raises(ToolCallError, match="the limit is 100"):
        await client(max_argument_chars=100).call(
            "segment_clauses", {"text": "x" * 200}, user="mira"
        )


async def test_segment_and_verify_round_trip_and_forward_the_user() -> None:
    async with running_clauselens() as (transport, recorder):
        lens = ClauseLens(client(transport))

        clauses = await lens.segment(TEXT, user="mira@halden.example")
        second = clauses[1]
        verdicts = await lens.verify(
            TEXT,
            [Span(second.char_start, second.char_end, second.text), Span(0, 4, "nope")],
            user="mira@halden.example",
        )

    assert [c.id for c in clauses] == ["cl_001", "cl_002"]
    assert TEXT[second.char_start : second.char_end] == second.text
    assert verdicts == [True, False]
    assert {h.get(USER_HEADER.lower().encode()) for h in recorder.headers} == {
        b"mira@halden.example"
    }


async def test_a_tool_error_is_a_tool_call_error() -> None:
    async with running_clauselens() as (transport, _):
        with pytest.raises(ToolCallError, match="returned an error"):
            await client(transport).call("verify_spans", {"text": TEXT, "spans": [{}]}, user="mira")


async def test_an_unreachable_server_is_a_tool_call_error() -> None:
    with pytest.raises(ToolCallError, match="segment_clauses call failed"):
        await MCPToolClient(
            "http://127.0.0.1:9/mcp",
            allowed_tools=ALLOWED_TOOLS,
            timeout_s=2,
            max_argument_chars=10_000,
        ).call("segment_clauses", {"text": TEXT}, user="mira")
