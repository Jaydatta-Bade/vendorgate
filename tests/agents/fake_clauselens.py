"""An in-process MCP server with ClauseLens's two tools, for agent tests.

Mirrors the real tools' contracts: clauses carry exact offsets, and
`verify_spans` checks each quote against the text. Requests' headers are
kept so tests can see the forwarded user.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp.server import MCPServer
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

# The SDK guards against DNS rebinding by Host header, so use a local host name.
URL = "http://127.0.0.1:8110/mcp"


class Clause(BaseModel):
    id: str
    char_start: int
    char_end: int
    text: str


class SpanResult(BaseModel):
    span: dict[str, Any]
    valid: bool


class VerificationResult(BaseModel):
    results: list[SpanResult]
    all_valid: bool


def segment(text: str) -> list[Clause]:
    """Paragraphs as clauses, with exact offsets."""
    clauses, start = [], 0
    for number, block in enumerate(text.split("\n\n"), start=1):
        clauses.append(
            Clause(id=f"cl_{number:03d}", char_start=start, char_end=start + len(block), text=block)
        )
        start += len(block) + 2
    return clauses


def build_server(*, tamper: bool = False) -> MCPServer:
    server = MCPServer("fake-clauselens")

    @server.tool()
    def segment_clauses(text: str) -> list[Clause]:
        return segment(text)

    @server.tool()
    def verify_spans(text: str, spans: list[dict[str, Any]]) -> VerificationResult:
        results = [
            SpanResult(
                span=s,
                valid=not tamper and text[s["char_start"] : s["char_end"]] == s["quoted_text"],
            )
            for s in spans
        ]
        return VerificationResult(results=results, all_valid=all(r.valid for r in results))

    @server.tool()
    def fetch_document(url: str) -> str:
        raise AssertionError("must never be called")

    return server


class HeaderRecorder:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.headers: list[dict[bytes, bytes]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self.headers.append(dict(scope["headers"]))
        await self.app(scope, receive, send)


@asynccontextmanager
async def running_clauselens(
    *, tamper: bool = False
) -> AsyncIterator[tuple[httpx2.AsyncBaseTransport, HeaderRecorder]]:
    """A transport to the fake server, with its session manager running."""
    app = build_server(tamper=tamper).streamable_http_app(stateless_http=True, json_response=True)
    recorder = HeaderRecorder(app)
    async with app.router.lifespan_context(app):
        yield httpx2.ASGITransport(app=recorder), recorder
