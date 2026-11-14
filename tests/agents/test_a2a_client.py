"""Retries in the orchestrator's A2A client: transient failures once, nothing else."""

from pathlib import Path

import httpx
import pytest
from starlette.types import ASGIApp, Receive, Scope, Send

from tests.agents.conftest import GOVERNANCE_URL, a2a_client, agent_settings, token_for
from tests.agents.test_governance_workflow import TASK, draft
from tests.llm import ScriptedLLM
from vendorgate.agents.governance.app import create_app
from vendorgate.domain import ReviewKind
from vendorgate.orchestrator.specialists import (
    DisabledSpecialistClient,
    RoutingSpecialistClient,
    SpecialistError,
    StubSpecialistClient,
)


class FailFirstCalls:
    """Answers the first `failures` JSON-RPC calls with `status`, then passes through."""

    def __init__(self, app: ASGIApp, *, status: int, failures: int) -> None:
        self.app, self.status, self.failures, self.calls = app, status, failures, 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            self.calls += 1
            if self.calls <= self.failures:
                await send({"type": "http.response.start", "status": self.status, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
        await self.app(scope, receive, send)


def flaky(key_dir: Path, status: int, failures: int) -> tuple[httpx.AsyncClient, FailFirstCalls]:
    app = FailFirstCalls(
        create_app(agent_settings(key_dir), llm=ScriptedLLM(draft()).llm),
        status=status,
        failures=failures,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=GOVERNANCE_URL), app


async def test_a_5xx_is_retried_once(key_dir: Path) -> None:
    http, app = flaky(key_dir, 503, failures=1)

    payload = await a2a_client(http).review(
        ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir)
    )

    assert payload["ai_risk_level"] == "high"
    assert app.calls == 2


async def test_a_second_5xx_fails_the_review(key_dir: Path) -> None:
    http, app = flaky(key_dir, 502, failures=2)

    with pytest.raises(SpecialistError, match="HTTP Error 502"):
        await a2a_client(http).review(ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir))
    assert app.calls == 2


async def test_a_4xx_is_not_retried(key_dir: Path) -> None:
    http, app = flaky(key_dir, 403, failures=1)

    with pytest.raises(SpecialistError, match="HTTP Error 403"):
        await a2a_client(http).review(ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir))
    assert app.calls == 1


async def test_an_unreachable_agent_fails_after_the_retry(key_dir: Path) -> None:
    attempts = 0

    def refuse(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("connection refused", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))

    with pytest.raises(SpecialistError, match="ai_governance agent"):
        await a2a_client(http).review(ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir))
    assert attempts == 2


async def test_routing_sends_each_kind_to_its_client(key_dir: Path) -> None:
    token = token_for(key_dir)
    routing = RoutingSpecialistClient(
        {ReviewKind.CONTRACT: StubSpecialistClient(), ReviewKind.POLICY: DisabledSpecialistClient()}
    )

    assert await routing.review(ReviewKind.CONTRACT, TASK, token=token) == {"findings": []}
    with pytest.raises(SpecialistError, match="policy agent is disabled"):
        await routing.review(ReviewKind.POLICY, TASK, token=token)
