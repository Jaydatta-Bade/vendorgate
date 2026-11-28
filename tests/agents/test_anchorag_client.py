"""The AnchorAG client against a fake AnchorAG over real MCP."""

import asyncio
from typing import Any

import pytest

from tests.agents.fake_anchorag import COLLECTION, SECURITY, running_anchorag
from vendorgate.agents.common.mcp import USER_HEADER, MCPToolClient, ToolCallError
from vendorgate.agents.policy.anchorag import ALLOWED_TOOLS, AnchorAG

URL = "http://127.0.0.1:8120/mcp"
USER = "mira@halden.example"


def mcp_client(transport: Any = None) -> MCPToolClient:
    return MCPToolClient(
        URL,
        allowed_tools=ALLOWED_TOOLS,
        timeout_s=5,
        max_argument_chars=10_000,
        transport=transport,
    )


async def test_search_returns_ranked_passages_and_forwards_the_user() -> None:
    async with running_anchorag() as (transport, recorder):
        hits = await AnchorAG(
            mcp_client(transport), collection=COLLECTION, max_concurrent=4
        ).search("notify personal data breach within hours", k=2, user=USER)

    assert hits[0].chunk_id == 24
    assert hits[0].document == SECURITY
    assert hits[0].section == "4. Incidents"
    assert len(hits) <= 2
    assert {h.get(USER_HEADER.lower().encode()) for h in recorder.headers} == {USER.encode()}


async def test_a_collection_off_the_server_allowlist_is_a_tool_error() -> None:
    async with running_anchorag() as (transport, _):
        index = AnchorAG(mcp_client(transport), collection="arxiv", max_concurrent=4)
        with pytest.raises(ToolCallError, match="not available on this server"):
            await index.search("spend approval", k=5, user=USER)


@pytest.mark.parametrize(
    ("query", "k", "reason"),
    [
        ("   ", 5, "non-blank"),
        ("x" * 1_001, 5, "non-blank"),
        ("spend", 0, "k must be"),
        ("spend", 21, "k must be"),
    ],
)
async def test_arguments_outside_anchorags_limits_are_refused_before_calling(
    query: str, k: int, reason: str
) -> None:
    # No transport: a call that got this far would fail to connect instead.
    index = AnchorAG(mcp_client(), collection=COLLECTION, max_concurrent=4)

    with pytest.raises(ToolCallError, match=reason):
        await index.search(query, k=k, user=USER)


class _Replying(MCPToolClient):
    def __init__(self, reply: Any) -> None:
        super().__init__(URL, allowed_tools=ALLOWED_TOOLS, timeout_s=1, max_argument_chars=1_000)
        self.reply = reply

    async def call(self, tool: str, arguments: Any, *, user: str) -> Any:
        return self.reply


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ({"results": "nope"}, "unexpected shape"),
        ({"collection": "arxiv", "results": []}, "answered from collection 'arxiv'"),
    ],
)
async def test_unusable_responses_are_tool_errors(reply: Any, reason: str) -> None:
    index = AnchorAG(_Replying(reply), collection=COLLECTION, max_concurrent=4)

    with pytest.raises(ToolCallError, match=reason):
        await index.search("spend", k=5, user=USER)


class _Slow(MCPToolClient):
    """Counts calls in flight; each takes a short while."""

    def __init__(self) -> None:
        super().__init__(URL, allowed_tools=ALLOWED_TOOLS, timeout_s=1, max_argument_chars=1_000)
        self.in_flight = 0
        self.peak = 0

    async def call(self, tool: str, arguments: Any, *, user: str) -> Any:
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0.01)
        self.in_flight -= 1
        return {"collection": COLLECTION, "results": []}


async def test_searches_in_flight_never_exceed_the_limit() -> None:
    client = _Slow()
    index = AnchorAG(client, collection=COLLECTION, max_concurrent=2)

    await asyncio.gather(*(index.search(f"topic {i}", k=5, user=USER) for i in range(12)))

    assert client.peak == 2
