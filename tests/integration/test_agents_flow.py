"""A full review with the real AI Governance agent over A2A (scripted model)."""

from pathlib import Path

import httpx
import pytest

from tests.agents.conftest import GOVERNANCE_URL, agent_settings
from tests.agents.test_governance_workflow import draft
from tests.integration.conftest import running_api, submission, wait_for_status
from tests.llm import ScriptedLLM
from vendorgate.agents.governance.app import create_app as create_governance_app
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
    configured = settings.model_copy(update=overrides | {"a2a_retry_backoff_s": 0})

    async with running_api(configured, specialists=None) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        paused = await wait_for_status(api, request_id, "awaiting_decision")

    (failure,) = paused["failures"]
    assert failure["step"] == "ai_governance_review"
    assert reason in failure["reason"]
    assert paused["score"]["recommendation"] == "manual_review"
