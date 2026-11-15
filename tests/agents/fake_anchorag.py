"""An in-process MCP server with AnchorAG's `search` tool, for agent tests.

Mirrors the real contract: an allowlisted collection, argument limits as
tool errors, and results with chunk id, document, section, text and score.
Scoring is word overlap, which is enough to make queries pick passages.
"""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx2
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from tests.agents.fake_clauselens import HeaderRecorder

COLLECTION = "vendorgate-policies"
PROCUREMENT = "Halden Group Procurement Policy for Software and SaaS"
SECURITY = "Halden Group Information Security Requirements for Vendors"


class SearchHit(BaseModel):
    chunk_id: int
    document: str
    section: str | None
    text: str
    score: float


class SearchResponse(BaseModel):
    collection: str
    results: list[SearchHit]


CHUNKS = (
    SearchHit(
        chunk_id=11,
        document=PROCUREMENT,
        section="3. Spend approval",
        text=(
            "## 3. Spend approval\n\n3.2 Annual cost above EUR 10,000 and up to EUR 100,000\n"
            "also needs approval from the department head."
        ),
        score=0,
    ),
    SearchHit(
        chunk_id=21,
        document=SECURITY,
        section="1. Certification",
        text=(
            "## 1. Certification\n\n1.1 Vendors processing confidential or personal data\n"
            "must hold a current SOC 2 Type II report or ISO/IEC 27001 certificate."
        ),
        score=0,
    ),
    SearchHit(
        chunk_id=24,
        document=SECURITY,
        section="4. Incidents",
        text=(
            "## 4. Incidents\n\n4.1 Vendors must notify Halden Group of a personal data\n"
            "breach within 48 hours of becoming aware of it."
        ),
        score=0,
    ),
)

_WORD = re.compile(r"[a-z0-9]+")


def _overlap(query: str, text: str) -> float:
    words = set(_WORD.findall(query.lower()))
    return len(words & set(_WORD.findall(text.lower()))) / max(len(words), 1)


def build_server() -> MCPServer:
    server = MCPServer("fake-anchorag")

    @server.tool()
    def search(
        query: Annotated[str, Field(min_length=1, max_length=1000)],
        collection: str,
        k: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> SearchResponse:
        if collection != COLLECTION:
            raise ToolError(f"Collection {collection!r} is not available on this server")
        scored = [c.model_copy(update={"score": _overlap(query, c.text)}) for c in CHUNKS]
        hits = sorted((c for c in scored if c.score > 0), key=lambda c: -c.score)[:k]
        return SearchResponse(collection=collection, results=hits)

    return server


@asynccontextmanager
async def running_anchorag() -> AsyncIterator[tuple[httpx2.AsyncBaseTransport, HeaderRecorder]]:
    """A transport to the fake server, with its session manager running."""
    app = build_server().streamable_http_app(stateless_http=True, json_response=True)
    recorder = HeaderRecorder(app)
    async with app.router.lifespan_context(app):
        yield httpx2.ASGITransport(app=recorder), recorder
