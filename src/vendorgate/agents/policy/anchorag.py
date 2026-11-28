"""AnchorAG's `search` tool over MCP, as the Policy agent uses it.

Only `search` is allowed, and only on the one collection set in settings;
the server enforces its own allowlist as well.
"""

import asyncio
from typing import Protocol

from pydantic import BaseModel, ValidationError

from vendorgate.agents.common.mcp import MCPToolClient, ToolCallError

SEARCH = "search"
ALLOWED_TOOLS = frozenset({SEARCH})
# AnchorAG's own limits on `search` arguments.
MAX_QUERY_CHARS = 1_000
MAX_K = 20


class PolicyChunk(BaseModel):
    """One retrieved passage of a policy document.

    `chunk_id` identifies the passage only until the policies are re-ingested.
    `score` is a reranker relevance score: higher is better, not a probability.
    """

    chunk_id: int
    document: str
    section: str | None
    text: str
    score: float


class _SearchResponse(BaseModel):
    collection: str
    results: list[PolicyChunk]


class PolicySearch(Protocol):
    """What the workflow needs from the policy index."""

    async def search(self, query: str, *, k: int, user: str) -> list[PolicyChunk]:
        """The `k` most relevant passages for `query`, best first."""
        ...


class AnchorAG:
    """`PolicySearch` backed by an AnchorAG MCP server and one collection.

    At most `max_concurrent` searches are in flight across all reviews this
    agent runs. AnchorAG reranks on CPU, so unbounded fan-out (six searches
    per review, several reviews at once) made searches queue on the server
    until they timed out. Waiting for a slot happens here, before the call,
    so the client's timeout measures only the search itself.
    """

    def __init__(self, client: MCPToolClient, *, collection: str, max_concurrent: int) -> None:
        self._client = client
        self._collection = collection
        self._slots = asyncio.Semaphore(max_concurrent)

    async def search(self, query: str, *, k: int, user: str) -> list[PolicyChunk]:
        """Search the policy collection.

        Raises:
            ToolCallError: for arguments outside AnchorAG's limits, a failed
                call, or a response of the wrong shape or collection.
        """
        if not query.strip() or len(query) > MAX_QUERY_CHARS:
            raise ToolCallError(f"search query must be 1-{MAX_QUERY_CHARS} non-blank characters")
        if not 1 <= k <= MAX_K:
            raise ToolCallError(f"search k must be 1-{MAX_K}, got {k}")
        async with self._slots:
            raw = await self._client.call(
                SEARCH, {"query": query, "collection": self._collection, "k": k}, user=user
            )
        try:
            response = _SearchResponse.model_validate(raw)
        except ValidationError as exc:
            raise ToolCallError(f"{SEARCH} returned an unexpected shape") from exc
        if response.collection != self._collection:
            raise ToolCallError(f"{SEARCH} answered from collection {response.collection!r}")
        return response.results
