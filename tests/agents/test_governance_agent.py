"""The governance agent over real A2A, with a scripted model."""

from datetime import timedelta
from pathlib import Path

import httpx
import jwt
import pytest
from a2a.client import ClientConfig, create_client
from a2a.helpers import new_data_message
from a2a.types import Role as A2ARole
from a2a.types import SendMessageRequest, TaskState

from tests.agents.conftest import GOVERNANCE_URL, REQUESTER, a2a_client, token_for
from tests.agents.test_governance_workflow import TASK, draft
from tests.llm import ScriptedLLM
from vendorgate.auth.devkeys import SERVICE_PRIVATE_KEY
from vendorgate.domain import AIRiskLevel, ReviewKind
from vendorgate.domain.base import utc_now
from vendorgate.guardrails import validate_ai_governance
from vendorgate.orchestrator.specialists import SpecialistError

HIGH_RISK = draft(eu_ai_act=[{"criterion_id": "high-risk-use", "explanation": "Recruitment."}])
GovernanceHttp = tuple[httpx.AsyncClient, ScriptedLLM]


@pytest.mark.parametrize("governance_http", [ScriptedLLM(HIGH_RISK)], indirect=True)
async def test_review_round_trip_returns_a_valid_assessment(
    governance_http: GovernanceHttp, key_dir: Path
) -> None:
    http, _ = governance_http

    payload = await a2a_client(http).review(
        ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir)
    )

    assessment = validate_ai_governance(payload).value
    assert assessment.ai_risk_level is AIRiskLevel.HIGH
    assert len(assessment.findings) == 1


@pytest.mark.parametrize("governance_http", [ScriptedLLM()], indirect=True)
async def test_card_and_health_are_public_and_the_card_asks_for_a_bearer_token(
    governance_http: GovernanceHttp,
) -> None:
    http, _ = governance_http

    card = await http.get("/.well-known/agent-card.json")
    health = await http.get("/healthz")

    assert health.json() == {"status": "ok"}
    body = card.json()
    assert body["skills"][0]["id"] == "ai_governance_review"
    assert body["securitySchemes"]["bearer"]["httpAuthSecurityScheme"]["scheme"] == "bearer"


def _unsigned_actor_token(key_dir: Path) -> str:
    now = utc_now()
    claims = {
        "iss": "vendorgate-orchestrator",
        "sub": REQUESTER.sub,
        "aud": "vendorgate-agent-ai_governance",
        "iat": now,
        "exp": now + timedelta(minutes=1),
    }
    return jwt.encode(claims, (key_dir / SERVICE_PRIVATE_KEY).read_bytes(), algorithm="RS256")


@pytest.mark.parametrize("governance_http", [ScriptedLLM()], indirect=True)
@pytest.mark.parametrize(
    ("token", "reason"),
    [
        (lambda _: "", "a bearer token is required"),
        (lambda keys: token_for(keys, ReviewKind.POLICY), "InvalidAudienceError"),
        (_unsigned_actor_token, "does not name the orchestrator as actor"),
    ],
)
async def test_calls_without_a_valid_delegated_token_are_refused(
    governance_http: GovernanceHttp, key_dir: Path, token: object, reason: str
) -> None:
    http, scripted = governance_http
    header = token(key_dir)  # type: ignore[operator]

    response = await http.post(
        "/", json={}, headers={"Authorization": f"Bearer {header}"} if header else {}
    )

    assert response.status_code == 401
    assert reason in response.json()["detail"]
    assert scripted.requests == []


@pytest.mark.parametrize("governance_http", [ScriptedLLM("model overloaded")], indirect=True)
async def test_model_failure_fails_the_task_with_its_reason(
    governance_http: GovernanceHttp, key_dir: Path
) -> None:
    http, _ = governance_http

    with pytest.raises(SpecialistError, match="agent failed the review: LLMCallError"):
        await a2a_client(http).review(ReviewKind.AI_GOVERNANCE, TASK, token=token_for(key_dir))


@pytest.mark.parametrize("governance_http", [ScriptedLLM()], indirect=True)
async def test_a_message_that_is_not_a_review_task_fails_the_task(
    governance_http: GovernanceHttp, key_dir: Path
) -> None:
    http, scripted = governance_http
    client = await create_client(
        GOVERNANCE_URL, client_config=ClientConfig(streaming=False, httpx_client=http)
    )
    http.headers["Authorization"] = f"Bearer {token_for(key_dir)}"
    request = SendMessageRequest(
        message=new_data_message({"not": "a task"}, role=A2ARole.ROLE_USER)
    )

    responses = [r async for r in client.send_message(request)]

    task = responses[-1].task
    assert task.status.state == TaskState.TASK_STATE_FAILED
    assert scripted.requests == []
