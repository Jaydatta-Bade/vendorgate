"""Full reviews with the real agents over A2A (scripted models, fake MCP servers)."""

from pathlib import Path

import httpx
import pytest

from tests.agents.conftest import (
    CONTRACT_URL,
    GOVERNANCE_URL,
    POLICY_URL,
    a2a_client,
    agent_settings,
    contract_client,
    policy_client,
)
from tests.agents.fake_anchorag import running_anchorag
from tests.agents.fake_clauselens import running_clauselens
from tests.agents.test_contract_workflow import risky
from tests.agents.test_governance_workflow import draft
from tests.agents.test_policy_workflow import SPEND_RULE, assessment, issue, plan
from tests.integration.conftest import running_api, submission, wait_for_status
from tests.llm import ScriptedLLM
from vendorgate.agents.contract.app import create_app as create_contract_app
from vendorgate.agents.governance.app import create_app as create_governance_app
from vendorgate.agents.policy.app import create_app as create_policy_app
from vendorgate.common.config import Settings
from vendorgate.domain import ReviewKind
from vendorgate.orchestrator.a2a_client import A2ASpecialistClient
from vendorgate.orchestrator.specialists import RoutingSpecialistClient, StubSpecialistClient

HIGH_RISK = draft(eu_ai_act=[{"criterion_id": "high-risk-use", "explanation": "Recruitment."}])


async def test_governance_agent_result_reaches_the_score(settings: Settings, key_dir: Path) -> None:
    scripted = ScriptedLLM(HIGH_RISK)
    agent = create_governance_app(agent_settings(key_dir), llm=scripted.llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=agent), base_url=GOVERNANCE_URL
    ) as http:
        specialists = RoutingSpecialistClient(
            {
                ReviewKind.CONTRACT: StubSpecialistClient(),
                ReviewKind.POLICY: StubSpecialistClient(),
                ReviewKind.AI_GOVERNANCE: A2ASpecialistClient(
                    {ReviewKind.AI_GOVERNANCE: GOVERNANCE_URL}, http, timeout_s=5
                ),
            }
        )
        async with running_api(settings, specialists=specialists) as api:
            request_id = (await api.post("/v1/requests", json=submission("hirelens"))).json()[
                "request_id"
            ]
            paused = await wait_for_status(api, request_id, "awaiting_decision")

    assert paused["failures"] == []
    assert paused["score"]["tier"] == "high"
    (finding,) = paused["findings"]
    assert finding["citation"]["source_id"] == "eu_ai_act/high-risk-use (Art. 6 and Annex III)"
    assert len(scripted.requests) == 1


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"ai_governance_review_mode": "disabled"}, "disabled by configuration"),
        (
            {"ai_governance_review_mode": "a2a", "ai_governance_agent_url": "http://127.0.0.1:9"},
            "ai_governance agent",
        ),
    ],
)
async def test_review_modes_from_settings_fail_safe(
    settings: Settings, overrides: dict[str, object], reason: str
) -> None:
    configured = settings.model_copy(
        update=overrides
        | {"a2a_retry_backoff_s": 0, "contract_review_mode": "stub", "policy_review_mode": "stub"}
    )

    async with running_api(configured, specialists=None) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        paused = await wait_for_status(api, request_id, "awaiting_decision")

    (failure,) = paused["failures"]
    assert failure["step"] == "ai_governance_review"
    assert reason in failure["reason"]
    assert paused["score"]["recommendation"] == "manual_review"


async def test_contract_agent_finding_reaches_the_score(settings: Settings, key_dir: Path) -> None:
    scripted = ScriptedLLM(risky(("cl_001", "training_on_customer_data", "critical")))
    async with running_clauselens() as (mcp, _):
        agent = create_contract_app(agent_settings(key_dir), llm=scripted.llm, mcp_transport=mcp)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=agent), base_url=CONTRACT_URL
        ) as http:
            specialists = RoutingSpecialistClient(
                {
                    ReviewKind.CONTRACT: contract_client(http),
                    ReviewKind.POLICY: StubSpecialistClient(),
                    ReviewKind.AI_GOVERNANCE: StubSpecialistClient(),
                }
            )
            async with running_api(settings, specialists=specialists) as api:
                request_id = (await api.post("/v1/requests", json=submission())).json()[
                    "request_id"
                ]
                paused = await wait_for_status(api, request_id, "awaiting_decision")

    (finding,) = paused["findings"]
    assert finding["review"] == "contract"
    assert finding["citation"]["quote"]
    assert paused["score"]["tier"] == "blocked"


async def test_all_three_agents_review_one_request(settings: Settings, key_dir: Path) -> None:
    contract_llm = ScriptedLLM(risky(("cl_001", "auto_renewal", "low")))
    policy_llm = ScriptedLLM(
        plan("annual cost above EUR 10,000 needs department head approval"),
        assessment(issue(11, "spend_approval", SPEND_RULE, "medium")),
    )
    governance_llm = ScriptedLLM(draft())
    keys = agent_settings(key_dir)
    async with running_clauselens() as (clauselens, _), running_anchorag() as (anchorag, _):
        agents = {
            CONTRACT_URL: create_contract_app(keys, llm=contract_llm.llm, mcp_transport=clauselens),
            POLICY_URL: create_policy_app(keys, llm=policy_llm.llm, mcp_transport=anchorag),
            GOVERNANCE_URL: create_governance_app(keys, llm=governance_llm.llm),
        }
        clients = {
            url: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=url)
            for url, app in agents.items()
        }
        async with clients[CONTRACT_URL], clients[POLICY_URL], clients[GOVERNANCE_URL]:
            specialists = RoutingSpecialistClient(
                {
                    ReviewKind.CONTRACT: contract_client(clients[CONTRACT_URL]),
                    ReviewKind.POLICY: policy_client(clients[POLICY_URL]),
                    ReviewKind.AI_GOVERNANCE: a2a_client(clients[GOVERNANCE_URL]),
                }
            )
            async with running_api(settings, specialists=specialists) as api:
                request_id = (await api.post("/v1/requests", json=submission())).json()[
                    "request_id"
                ]
                paused = await wait_for_status(api, request_id, "awaiting_decision")

    assert paused["failures"] == []
    reviews = sorted(f["review"] for f in paused["findings"])
    assert reviews == ["contract", "policy"]
    assert [len(llm.requests) for llm in (contract_llm, policy_llm, governance_llm)] == [1, 2, 1]
