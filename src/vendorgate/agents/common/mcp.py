"""Calling tools on an MCP server from an agent (ADR-0008).

Each agent gets a client per server with an explicit tool allowlist: the
model never picks tools, code does, and anything off the list is refused
before a request is sent. Arguments are size-checked, calls time out, and
the user the agent acts for travels as a header for the server's logs.
"""

import json
from collections.abc import Mapping
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent

USER_HEADER = "X-VendorGate-User"


class ToolCallError(Exception):
    """A tool call was refused, failed, or returned something unusable."""


class MCPToolClient:
    """Calls allowlisted tools on one MCP server over streamable HTTP."""

    def __init__(
        self,
        url: str,
        *,
        allowed_tools: frozenset[str],
        timeout_s: float,
        max_argument_chars: int,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = url
        self._allowed = allowed_tools
        self._timeout_s = timeout_s
        self._max_argument_chars = max_argument_chars
        self._transport = transport

    async def call(self, tool: str, arguments: Mapping[str, Any], *, user: str) -> Any:
        """Call `tool` and return its result as plain JSON data.

        One short session per call: an agent makes a handful of calls per
        review, so pooling sessions is not worth the shared state.

        Raises:
            ToolCallError: for a tool off the allowlist, oversized arguments,
                a transport failure, or an error result.
        """
        if tool not in self._allowed:
            raise ToolCallError(f"tool {tool!r} is not allowed for this agent")
        size = len(json.dumps(arguments))
        if size > self._max_argument_chars:
            raise ToolCallError(
                f"{tool} arguments are {size} characters; the limit is {self._max_argument_chars}"
            )
        try:
            async with (
                httpx2.AsyncClient(
                    headers={USER_HEADER: user},
                    timeout=self._timeout_s,
                    transport=self._transport,
                ) as http,
                streamable_http_client(self._url, http_client=http) as (read, write),
                ClientSession(read, write, read_timeout_seconds=self._timeout_s) as session,
            ):
                await session.initialize()
                result = await session.call_tool(tool, dict(arguments))
        except (httpx2.HTTPError, OSError, TimeoutError, MCPError) as exc:
            raise ToolCallError(f"{tool} call failed: {type(exc).__name__}: {exc}") from exc
        except ExceptionGroup as group:
            # The SDK runs its transport in a task group, so failures can
            # arrive wrapped; report the first underlying error.
            first = _first_leaf(group)
            raise ToolCallError(f"{tool} call failed: {type(first).__name__}: {first}") from group
        if not isinstance(result, CallToolResult):
            raise ToolCallError(f"{tool} returned an unexpected result type")
        if result.is_error:
            raise ToolCallError(f"{tool} returned an error: {_text(result)[:300]}")
        return _data(result)


def _first_leaf(group: BaseExceptionGroup[Exception]) -> BaseException:
    first = group.exceptions[0]
    return _first_leaf(first) if isinstance(first, BaseExceptionGroup) else first


def _data(result: CallToolResult) -> Any:
    """Structured content if present, else the JSON in the first text block.

    Servers wrap non-object returns (such as lists) as `{"result": ...}`.
    """
    data: Any = result.structured_content
    if data is None:
        try:
            data = json.loads(_text(result))
        except json.JSONDecodeError as exc:
            raise ToolCallError("tool returned no JSON content") from exc
    if isinstance(data, dict) and set(data) == {"result"}:
        return data["result"]
    return data


def _text(result: CallToolResult) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextContent))
