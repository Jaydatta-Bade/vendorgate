"""The Policy agent over real A2A, calling a fake AnchorAG over real MCP."""

from pathlib import Path

import httpx
import pytest

from tests.agents.conftest import POLICY_URL, REQUESTER, agent_settings, policy_client, token_for
from tests.agents.fake_anchorag import SECURITY, running_anchorag
from tests.agents.test_policy_workflow import BREACH_RULE, TASK, assessment, issue, plan
from tests.llm import ScriptedLLM
from vendorgate.agents.common.mcp import USER_HEADER
from vendorgate.agents.policy.app import create_app
from vendorgate.domain import ReviewKind
from vendorgate.guardrails import validate_policy_review
from vendorgate.orchestrator.specialists import SpecialistError


async def test_policy_review_round_trip(key_dir: Path) -> None:
    scripted = ScriptedLLM(
        plan("vendors must notify a personal data breach within 48 hours"),
        assessment(issue(24, "breach_notification", BREACH_RULE, "high")),
    )
    async with running_anchorag() as (mcp, recorder):
        app = create_app(agent_settings(key_dir), llm=scripted.llm, mcp_transport=mcp)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=POLICY_URL
        ) as http:
            payload = await policy_client(http).review(
                ReviewKind.POLICY, TASK, token=token_for(key_dir, ReviewKind.POLICY)
            )

    (finding,) = validate_policy_review(payload).value.findings
    assert finding.citation.source_id == f"{SECURITY} § 4. Incidents"
    users = {h.get(USER_HEADER.lower().encode()) for h in recorder.headers}
    assert users == {REQUESTER.sub.encode()}


async def test_unreachable_anchorag_fails_the_review(key_dir: Path) -> None:
    settings = agent_settings(key_dir, anchorag_url="http://127.0.0.1:9/mcp", mcp_timeout_s=2)
    app = create_app(settings, llm=ScriptedLLM(plan("spend approval")).llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=POLICY_URL
    ) as http:
        with pytest.raises(SpecialistError, match="ToolCallError: search call failed"):
            await policy_client(http).review(
                ReviewKind.POLICY, TASK, token=token_for(key_dir, ReviewKind.POLICY)
            )


async def test_a_token_for_another_agent_is_rejected(key_dir: Path) -> None:
    app = create_app(agent_settings(key_dir), llm=ScriptedLLM().llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=POLICY_URL
    ) as http:
        card = await http.get("/.well-known/agent-card.json")
        with pytest.raises(SpecialistError):
            await policy_client(http).review(
                ReviewKind.POLICY, TASK, token=token_for(key_dir, ReviewKind.CONTRACT)
            )

    assert card.json()["skills"][0]["id"] == "policy_review"
