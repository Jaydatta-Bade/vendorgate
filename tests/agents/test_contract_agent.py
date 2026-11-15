"""The Contract agent over real A2A, calling a fake ClauseLens over real MCP."""

from pathlib import Path

import httpx
import pytest

from tests.agents.conftest import (
    CONTRACT_URL,
    REQUESTER,
    agent_settings,
    contract_client,
    token_for,
)
from tests.agents.fake_clauselens import running_clauselens
from tests.agents.test_contract_workflow import CONTRACT, TASK, risky
from tests.llm import ScriptedLLM
from vendorgate.agents.common.mcp import USER_HEADER
from vendorgate.agents.contract.app import create_app
from vendorgate.domain import ReviewKind
from vendorgate.guardrails import validate_contract_review
from vendorgate.orchestrator.specialists import SpecialistError


@pytest.mark.parametrize("tamper", [False, True])
async def test_contract_review_round_trip(key_dir: Path, tamper: bool) -> None:
    scripted = ScriptedLLM(risky(("cl_002", "liability_cap", "high")))
    async with running_clauselens(tamper=tamper) as (mcp, recorder):
        app = create_app(agent_settings(key_dir), llm=scripted.llm, mcp_transport=mcp)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=CONTRACT_URL
        ) as http:
            payload = await contract_client(http).review(
                ReviewKind.CONTRACT, TASK, token=token_for(key_dir, ReviewKind.CONTRACT)
            )

    findings = validate_contract_review(payload).value.findings
    if tamper:
        assert findings == ()
    else:
        (finding,) = findings
        assert finding.citation.quote is not None
        assert finding.citation.quote in CONTRACT
    users = {h.get(USER_HEADER.lower().encode()) for h in recorder.headers}
    assert users == {REQUESTER.sub.encode()}


async def test_unreachable_clauselens_fails_the_review(key_dir: Path) -> None:
    settings = agent_settings(key_dir, clauselens_url="http://127.0.0.1:9/mcp", mcp_timeout_s=2)
    app = create_app(settings, llm=ScriptedLLM().llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=CONTRACT_URL
    ) as http:
        with pytest.raises(SpecialistError, match="ToolCallError: segment_clauses call failed"):
            await contract_client(http).review(
                ReviewKind.CONTRACT, TASK, token=token_for(key_dir, ReviewKind.CONTRACT)
            )
