"""The two ClauseLens tools the Contract agent uses, over MCP.

Only `segment_clauses` and `verify_spans` are allowed; ClauseLens's
`fetch_document` (which fetches URLs) is never called.
"""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

from vendorgate.agents.common.mcp import MCPToolClient, ToolCallError

SEGMENT = "segment_clauses"
VERIFY = "verify_spans"
ALLOWED_TOOLS = frozenset({SEGMENT, VERIFY})


class Clause(BaseModel):
    """A clause with exact offsets: `text[char_start:char_end] == clause.text`."""

    id: str
    char_start: int
    char_end: int
    text: str


@dataclass(frozen=True, slots=True)
class Span:
    """A quote and where it should sit in the contract."""

    char_start: int
    char_end: int
    quoted_text: str


class ClauseTools(Protocol):
    """What the workflow needs from ClauseLens."""

    async def segment(self, text: str, *, user: str) -> list[Clause]:
        """Split the contract into clauses."""
        ...

    async def verify(self, text: str, spans: list[Span], *, user: str) -> list[bool]:
        """Whether each span is verbatim at its offsets, in order."""
        ...


class ClauseLens:
    """`ClauseTools` backed by a ClauseLens MCP server."""

    def __init__(self, client: MCPToolClient) -> None:
        self._client = client

    async def segment(self, text: str, *, user: str) -> list[Clause]:
        """Split `text` into clauses via `segment_clauses`."""
        raw = await self._client.call(SEGMENT, {"text": text}, user=user)
        try:
            return [Clause.model_validate(item) for item in raw]
        except (TypeError, ValidationError) as exc:
            raise ToolCallError(f"{SEGMENT} returned an unexpected shape") from exc

    async def verify(self, text: str, spans: list[Span], *, user: str) -> list[bool]:
        """Check spans via `verify_spans`."""
        arguments = {
            "text": text,
            "spans": [
                {"char_start": s.char_start, "char_end": s.char_end, "quoted_text": s.quoted_text}
                for s in spans
            ],
        }
        raw = await self._client.call(VERIFY, arguments, user=user)
        try:
            results = raw["results"]
            valid = [bool(r["valid"]) for r in results]
        except (TypeError, KeyError) as exc:
            raise ToolCallError(f"{VERIFY} returned an unexpected shape") from exc
        if len(valid) != len(spans):
            raise ToolCallError(f"{VERIFY} checked {len(valid)} of {len(spans)} spans")
        return valid
