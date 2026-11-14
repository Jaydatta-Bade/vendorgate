"""Authentication and authorization through the real API (ADR-0004, ADR-0013)."""

import asyncio
import json
from typing import Any
from uuid import UUID

import jwt
import pytest

from tests.integration.conftest import (
    APPROVAL,
    APPROVER,
    REQUESTER,
    as_approver,
    bearer,
    running_api,
    submission,
    wait_for_status,
)
from tests.integration.test_review_lifecycle import BlockedSpecialists, event_types
from tests.orchestrator.conftest import RecordingSpecialists
from vendorgate.auth import agent_audience
from vendorgate.auth.devkeys import SERVICE_PUBLIC_KEY
from vendorgate.common.config import Settings
from vendorgate.domain import ReviewKind, Role
from vendorgate.orchestrator.checkpoint import postgres_checkpointer
from vendorgate.orchestrator.graph import build_graph
from vendorgate.orchestrator.runner import thread_config
from vendorgate.store import Pool

OUTSIDER = "omar.koch@halden.example"
ADMIN = "ada.admin@halden.example"


async def paused_request(api: Any) -> str:
    request_id: str = (await api.post("/v1/requests", json=submission())).json()["request_id"]
    await wait_for_status(api, request_id, "awaiting_decision")
    return request_id


async def test_calls_without_a_valid_token_get_401(settings: Settings) -> None:
    async with running_api(settings) as api:
        missing = await api.get(
            "/v1/requests/00000000-0000-0000-0000-000000000000", headers={"Authorization": ""}
        )
        garbage = await api.post(
            "/v1/requests", json=submission(), headers={"Authorization": "Bearer not-a-jwt"}
        )
        health = await api.get("/healthz", headers={"Authorization": ""})

    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"
    assert garbage.status_code == 401
    assert garbage.json()["title"] == "Invalid token"
    assert health.status_code == 200


async def test_submitting_needs_the_requester_role(settings: Settings) -> None:
    async with running_api(settings) as api:
        response = await api.post("/v1/requests", json=submission(), headers=as_approver(settings))

    assert response.status_code == 403


async def test_requester_comes_from_the_token_not_the_body(settings: Settings) -> None:
    body = submission()
    body["request"]["requester"] = "someone.else@halden.example"

    async with running_api(settings) as api:
        smuggled = await api.post("/v1/requests", json=body)
        request_id = await paused_request(api)
        view = (await api.get(f"/v1/requests/{request_id}")).json()

    assert smuggled.status_code == 422
    assert view["requester"] == REQUESTER


async def test_requester_cannot_approve_their_own_request(settings: Settings) -> None:
    self_approver = bearer(settings, REQUESTER, Role.REQUESTER, Role.APPROVER)
    async with running_api(settings) as api:
        request_id = await paused_request(api)

        response = await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=self_approver
        )
        still = (await api.get(f"/v1/requests/{request_id}")).json()

    assert response.status_code == 403
    assert response.json()["detail"] == "you cannot decide on your own request"
    assert still["status"] == "awaiting_decision"


@pytest.mark.parametrize(
    ("roles", "status"),
    [
        # Admins can read the request, so they learn why they cannot decide.
        ((Role.ADMIN,), 403),
        # Callers who cannot even read it get the same 404 as for an unknown id.
        ((Role.REQUESTER,), 404),
        ((), 404),
    ],
)
async def test_deciding_needs_the_approver_role(
    settings: Settings, roles: tuple[Role, ...], status: int
) -> None:
    async with running_api(settings) as api:
        request_id = await paused_request(api)

        response = await api.post(
            f"/v1/requests/{request_id}/decision",
            json=APPROVAL,
            headers=bearer(settings, OUTSIDER, *roles),
        )

    assert response.status_code == status


async def test_only_the_requester_approvers_and_admins_can_read(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = await paused_request(api)
        path = f"/v1/requests/{request_id}"

        outsider = bearer(settings, OUTSIDER, Role.REQUESTER)
        hidden = await api.get(path, headers=outsider)
        hidden_events = await api.get(f"{path}/events", headers=outsider)
        approver = await api.get(path, headers=as_approver(settings))
        admin = await api.get(path, headers=bearer(settings, ADMIN, Role.ADMIN))
        own = await api.get(path)

    assert hidden.status_code == 404
    assert hidden.json()["detail"] == f"request {request_id} does not exist"
    assert hidden_events.status_code == 404
    assert [approver.status_code, admin.status_code, own.status_code] == [200, 200, 200]


async def test_approver_and_audit_actors_come_from_tokens(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = await paused_request(api)
        decided = await api.post(
            f"/v1/requests/{request_id}/decision",
            json={"outcome": "approved", "approver": "forged@halden.example"},
            headers=as_approver(settings),
        )
        approved = await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )
        events = (await api.get(f"/v1/requests/{request_id}/events")).text

    assert decided.status_code == 422
    assert approved.json()["decision"]["approver"] == APPROVER
    actors = {
        event: actor
        for event, actor in zip(event_types(events), _actors(events), strict=True)
        if event in {"request_received", "decision_recorded"}
    }
    assert actors == {"request_received": REQUESTER, "decision_recorded": APPROVER}


def _actors(stream: str) -> list[str]:
    return [
        json.loads(line.removeprefix("data: "))["actor"]
        for line in stream.splitlines()
        if line.startswith("data:")
    ]


async def test_submissions_are_rate_limited_per_caller(settings: Settings) -> None:
    limited = settings.model_copy(update={"submissions_per_minute": 2})
    async with running_api(limited, specialists=BlockedSpecialists()) as api:
        responses = [await api.post("/v1/requests", json=submission()) for _ in range(3)]
        other = await api.post(
            "/v1/requests",
            json=submission(),
            headers=bearer(settings, OUTSIDER, Role.REQUESTER),
        )

    assert [r.status_code for r in responses] == [202, 202, 429]
    assert int(responses[2].headers["retry-after"]) >= 1
    assert other.status_code == 202


async def test_each_agent_gets_a_token_for_the_requester_and_only_itself(
    settings: Settings,
) -> None:
    specialists = RecordingSpecialists()
    async with running_api(settings, specialists=specialists) as api:
        await paused_request(api)

    public_key = (settings.service_signing_key_path.parent / SERVICE_PUBLIC_KEY).read_bytes()
    assert set(specialists.tokens) == set(ReviewKind) - {ReviewKind.INTAKE}
    for kind, token in specialists.tokens.items():
        claims = jwt.decode(token, public_key, algorithms=["RS256"], audience=agent_audience(kind))
        assert claims["sub"] == REQUESTER
        assert claims["act"] == {"sub": "vendorgate-orchestrator"}


async def test_version_1_run_cut_short_mid_review_must_be_resubmitted(
    settings: Settings, pool: Pool
) -> None:
    async with running_api(settings, specialists=BlockedSpecialists()) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await asyncio.sleep(0.3)
    # Make the stored run look like one started before Phase 4.
    graph = build_graph(postgres_checkpointer(pool))
    await graph.aupdate_state(
        thread_config(UUID(request_id)), {"graph_version": "1"}, as_node="intake"
    )

    async with running_api(settings) as restarted:
        failed = await wait_for_status(restarted, request_id, "failed")
        events = (await restarted.get(f"/v1/requests/{request_id}/events")).text

    assert failed["decision"] is None
    assert "started under graph version '1'; please resubmit" in events


async def test_version_1_run_paused_at_approval_still_resumes(
    settings: Settings, pool: Pool
) -> None:
    async with running_api(settings) as api:
        request_id = await paused_request(api)
    graph = build_graph(postgres_checkpointer(pool))
    await graph.aupdate_state(
        thread_config(UUID(request_id)), {"graph_version": "1"}, as_node="score"
    )
    assert (await graph.aget_state(thread_config(UUID(request_id)))).next == ("approval",)

    async with running_api(settings) as restarted:
        decided = await restarted.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )

    assert decided.status_code == 200
    assert decided.json()["status"] == "decided"
