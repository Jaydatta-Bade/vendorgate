"""The system under evaluation: the real graph and agents in one process.

Agents run in-process over A2A (ASGI transport) with the configured model
and prompts, and call the real ClauseLens and AnchorAG MCP servers. Runs stop
at the approval pause; nothing is written to the VendorGate database.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from langgraph.checkpoint.memory import InMemorySaver

from evals.cases import Case, build_submission
from vendorgate.agents.contract.app import create_app as contract_app
from vendorgate.agents.governance.app import create_app as governance_app
from vendorgate.agents.policy.app import create_app as policy_app
from vendorgate.auth import ServiceTokenIssuer
from vendorgate.common.config import Settings
from vendorgate.common.cost import total_cost_usd
from vendorgate.domain import Caller, Decision, ReviewKind, RiskScore, Role
from vendorgate.guardrails import PresidioRedactor
from vendorgate.orchestrator.a2a_client import A2ASpecialistClient
from vendorgate.orchestrator.checkpoint import checkpoint_serializer
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import build_graph
from vendorgate.orchestrator.parsing import AnthropicRequestParser
from vendorgate.orchestrator.runner import start_review
from vendorgate.orchestrator.specialists import RoutingSpecialistClient

_AGENTS = {
    ReviewKind.CONTRACT: contract_app,
    ReviewKind.POLICY: policy_app,
    ReviewKind.AI_GOVERNANCE: governance_app,
}


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one review produced, as plain JSON-ready data."""

    case_id: str
    repeat: int
    tier: str | None
    recommendation: str | None
    ai_risk_level: str | None
    findings: list[dict[str, Any]]
    failures: list[dict[str, str]]
    dropped_findings: int
    duration_s: float
    cost_usd: float | None
    usage: list[dict[str, Any]]
    error: str | None = None

    def as_outputs(self) -> dict[str, Any]:
        """The outputs dict the scorers read."""
        return {
            "tier": self.tier,
            "recommendation": self.recommendation,
            "ai_risk_level": self.ai_risk_level,
            "findings": self.findings,
            "failures": self.failures,
            "dropped_findings": self.dropped_findings,
            "error": self.error,
        }


class _NoDecisions:
    """Eval runs stop at approval; recording a decision would be a bug."""

    async def record_decision(
        self, decision: Decision, score: RiskScore, versions: Mapping[str, str]
    ) -> None:
        raise AssertionError("eval runs never reach a decision")


@asynccontextmanager
async def pipeline(settings: Settings) -> AsyncIterator[Pipeline]:
    """Start the agents in-process and load Presidio once."""
    async with AsyncExitStack() as stack:
        clients = {}
        for kind, factory in _AGENTS.items():
            url = f"http://{kind}.eval"
            http = await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=factory(settings)), base_url=url
                )
            )
            clients[kind] = A2ASpecialistClient(
                {kind: url},
                http,
                timeout_s=settings.agent_time_limit_s + 5,
                backoff_s=settings.a2a_retry_backoff_s,
            )
        redactor = await asyncio.to_thread(PresidioRedactor)
        yield Pipeline(settings, RoutingSpecialistClient(clients), redactor)


class Pipeline:
    """Runs eval cases through the graph."""

    def __init__(
        self, settings: Settings, specialists: RoutingSpecialistClient, redactor: PresidioRedactor
    ) -> None:
        self._settings = settings
        self._redactor = redactor
        self._graph = build_graph(InMemorySaver(serde=checkpoint_serializer()))
        self._context = ReviewContext(
            parser=AnthropicRequestParser.from_settings(settings),
            specialists=specialists,
            recorder=_NoDecisions(),
            agent_tokens=ServiceTokenIssuer(
                settings.service_signing_key_path.read_bytes(),
                ttl_s=settings.service_token_ttl_s,
            ),
            review_timeout_s=settings.review_timeout_s,
            policy_currency=settings.policy_currency,
            versions={},
        )

    async def review(self, case: Case, repeat: int) -> Outcome:
        """Run one case to the approval pause."""
        request, documents = build_submission(case)
        caller = Caller(sub=request.requester, roles=frozenset({Role.REQUESTER}))
        started = time.monotonic()
        state = await start_review(
            self._graph,
            caller=caller,
            request=request,
            documents=documents,
            redactor=self._redactor,
            context=self._context,
        )
        duration = time.monotonic() - started
        score = state.get("score")
        governance = state.get("ai_governance_review")
        usage = state.get("usage", [])
        return Outcome(
            case_id=case.id,
            repeat=repeat,
            tier=str(score.tier) if score else None,
            recommendation=str(score.recommendation) if score else None,
            ai_risk_level=str(governance.ai_risk_level) if governance else None,
            findings=[f.model_dump(mode="json") for f in state.get("findings", [])],
            failures=[f.model_dump(mode="json") for f in state.get("failures", [])],
            dropped_findings=state.get("dropped_findings", 0),
            duration_s=duration,
            cost_usd=total_cost_usd(usage, self._settings.llm_prices),
            usage=[u.model_dump(mode="json") for u in usage],
        )
