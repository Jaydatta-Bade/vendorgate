from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from tests.llm import ScriptedLLM
from vendorgate.agents.governance.app import create_app
from vendorgate.auth import ServiceTokenIssuer
from vendorgate.auth.devkeys import SERVICE_PRIVATE_KEY, SERVICE_PUBLIC_KEY
from vendorgate.common.config import Settings
from vendorgate.domain import Caller, ReviewKind, Role
from vendorgate.orchestrator.a2a_client import A2ASpecialistClient

GOVERNANCE_URL = "http://governance.test"
REQUESTER = Caller(sub="mira@halden.example", roles=frozenset({Role.REQUESTER}))


def agent_settings(key_dir: Path, **overrides: object) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://unused@localhost/unused",  # type: ignore[arg-type]
        service_public_key_path=key_dir / SERVICE_PUBLIC_KEY,
        log_json=False,
        **overrides,  # type: ignore[arg-type]
    )


def token_for(key_dir: Path, kind: ReviewKind = ReviewKind.AI_GOVERNANCE) -> str:
    issuer = ServiceTokenIssuer((key_dir / SERVICE_PRIVATE_KEY).read_bytes(), ttl_s=60)
    return issuer.for_agent(kind, REQUESTER)


@pytest.fixture
async def governance_http(
    key_dir: Path, request: pytest.FixtureRequest
) -> AsyncIterator[tuple[httpx.AsyncClient, ScriptedLLM]]:
    """An HTTP client wired to an in-process governance agent with a scripted model."""
    scripted: ScriptedLLM = request.param
    app = create_app(agent_settings(key_dir), llm=scripted.llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=GOVERNANCE_URL
    ) as http:
        yield http, scripted


def a2a_client(http: httpx.AsyncClient, *, backoff_s: float = 0) -> A2ASpecialistClient:
    return A2ASpecialistClient(
        {ReviewKind.AI_GOVERNANCE: GOVERNANCE_URL}, http, timeout_s=5, backoff_s=backoff_s
    )


CONTRACT_URL = "http://contract.test"


def contract_client(http: httpx.AsyncClient) -> A2ASpecialistClient:
    return A2ASpecialistClient({ReviewKind.CONTRACT: CONTRACT_URL}, http, timeout_s=5, backoff_s=0)


POLICY_URL = "http://policy.test"


def policy_client(http: httpx.AsyncClient) -> A2ASpecialistClient:
    return A2ASpecialistClient({ReviewKind.POLICY: POLICY_URL}, http, timeout_s=5, backoff_s=0)
