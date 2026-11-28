"""The API against a real Postgres: approvals that survive restarts, and their audit trail."""

import asyncio
import json
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest

from tests.integration.conftest import (
    APPROVAL,
    APPROVER,
    as_approver,
    running_api,
    submission,
    wait_for_status,
)
from tests.orchestrator.conftest import RecordingSpecialists
from tests.pdfs import text_pdf
from vendorgate.api.problems import PROBLEM_JSON
from vendorgate.common.config import Settings
from vendorgate.domain import ReviewKind, ReviewTask, VendorRequest
from vendorgate.domain.base import utc_now
from vendorgate.guardrails import TextKind
from vendorgate.ingest import DocumentFetcher
from vendorgate.orchestrator import runner
from vendorgate.orchestrator.checkpoint import postgres_checkpointer
from vendorgate.orchestrator.parsing import ParseResult
from vendorgate.orchestrator.specialists import SpecialistPayload
from vendorgate.packs import load_vendor_pack
from vendorgate.retention import purge_expired_documents
from vendorgate.store import Pool, ReviewStore


class BlockedSpecialists(RecordingSpecialists):
    """Never answers, so a run is still in flight when the app stops."""

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


def event_types(stream: str) -> list[str]:
    return [
        line.removeprefix("event: ") for line in stream.splitlines() if line.startswith("event:")
    ]


async def test_request_pauses_for_approval_then_decision_completes(settings: Settings) -> None:
    async with running_api(settings) as api:
        accepted = await api.post("/v1/requests", json=submission())
        request_id = accepted.json()["request_id"]

        paused = await wait_for_status(api, request_id, "awaiting_decision")
        decided = await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )
        events = await api.get(f"/v1/requests/{request_id}/events")

    assert accepted.status_code == 202
    assert accepted.headers["location"] == f"/v1/requests/{request_id}"
    assert paused["score"]["tier"] == "low"
    assert paused["decision"] is None
    assert decided.status_code == 200
    assert decided.json()["status"] == "decided"
    assert decided.json()["decision"]["approver"] == APPROVER
    types = event_types(events.text)
    assert types[0] == "request_received"
    assert types.index("awaiting_decision") < types.index("decision_recorded")
    assert {"intake", "parse_request", "score", "approval", "act"} <= set(_steps(events.text))


def _steps(stream: str) -> list[str]:
    data = [
        json.loads(line.removeprefix("data: "))
        for line in stream.splitlines()
        if line.startswith("data:")
    ]
    return [d["payload"]["step"] for d in data if "step" in d["payload"]]


async def test_paused_approval_survives_a_restart(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")

    async with running_api(settings) as restarted:
        decided = await restarted.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )

    assert decided.status_code == 200
    assert decided.json()["status"] == "decided"
    assert decided.json()["findings"] == []


async def test_run_cut_short_by_a_stop_is_recovered_at_start_up(settings: Settings) -> None:
    async with running_api(settings, specialists=BlockedSpecialists()) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await asyncio.sleep(0.3)
        assert (await api.get(f"/v1/requests/{request_id}")).json()["status"] == "running"

    async with running_api(settings) as restarted:
        recovered = await wait_for_status(restarted, request_id, "awaiting_decision")

    assert recovered["score"]["tier"] == "low"


async def test_request_lost_before_its_first_checkpoint_is_failed_at_start_up(
    settings: Settings, pool: Pool
) -> None:
    request = load_vendor_pack("tallyboard").request.model_copy(update={"request_id": uuid4()})
    await ReviewStore(pool).admit(
        request, idempotency_key=None, submission_hash="x", graph_version="1"
    )

    async with running_api(settings) as api:
        failed = await wait_for_status(api, request.request_id, "failed")
        events = await api.get(f"/v1/requests/{request.request_id}/events")

    assert failed["finished_at"] is not None
    assert "please resubmit" in events.text


async def test_concurrent_decisions_one_wins_the_other_gets_409(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")
        rejection = {
            "outcome": "rejected",
            "comment": "Duplicate of an existing tool.",
        }

        responses = await asyncio.gather(
            api.post(
                f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
            ),
            api.post(
                f"/v1/requests/{request_id}/decision",
                json=rejection,
                headers=as_approver(settings, "omar.approver@halden.example"),
            ),
        )
        final = (await api.get(f"/v1/requests/{request_id}")).json()

    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r for r in responses if r.status_code == 200).json()
    assert final["decision"] == winner["decision"]
    loser = next(r for r in responses if r.status_code == 409)
    assert loser.headers["content-type"] == PROBLEM_JSON


async def test_decision_on_a_request_that_is_not_waiting_is_refused(settings: Settings) -> None:
    async with running_api(settings, specialists=BlockedSpecialists()) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]

        early = await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )
        unknown = await api.post(
            f"/v1/requests/{uuid4()}/decision", json=APPROVAL, headers=as_approver(settings)
        )

    assert early.status_code == 409
    assert unknown.status_code == 404


async def test_rejection_without_a_comment_is_invalid(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")

        response = await api.post(
            f"/v1/requests/{request_id}/decision",
            json={"outcome": "rejected"},
            headers=as_approver(settings),
        )
        still = (await api.get(f"/v1/requests/{request_id}")).json()

    assert response.status_code == 422
    assert still["status"] == "awaiting_decision"


async def test_paused_run_from_a_dropped_graph_version_needs_a_restart(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")
    monkeypatch.setattr(runner, "RESUMABLE_GRAPH_VERSIONS", frozenset({"next"}))

    async with running_api(settings) as upgraded:
        refused = await upgraded.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )
        after = (await upgraded.get(f"/v1/requests/{request_id}")).json()

    assert refused.status_code == 409
    assert refused.json()["title"] == "Review must be restarted"
    assert after["status"] == "awaiting_decision"


async def test_same_idempotency_key_returns_the_same_request(settings: Settings) -> None:
    key = {"Idempotency-Key": f"submit-{uuid4()}"}
    async with running_api(settings) as api:
        first = await api.post("/v1/requests", json=submission(), headers=key)
        again = await api.post("/v1/requests", json=submission(), headers=key)
        changed = await api.post("/v1/requests", json=submission(user_count=999), headers=key)
        request_id = first.json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")
        await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )
        events = await api.get(f"/v1/requests/{request_id}/events")

    assert again.status_code == 202
    assert again.json()["request_id"] == request_id
    assert event_types(events.text).count("request_received") == 1
    assert changed.status_code == 422
    assert changed.json()["title"] == "Idempotency key reused"


async def test_audit_events_cannot_be_changed_or_removed(settings: Settings) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")

    dsn = settings.database_url.get_secret_value()
    statements = [
        "UPDATE audit_events SET actor = 'someone else' WHERE request_id = %s",
        "DELETE FROM audit_events WHERE request_id = %s",
    ]
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        for statement in statements:
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                await conn.execute(statement, (UUID(request_id),))
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            await conn.execute("TRUNCATE audit_events CASCADE")


async def test_purge_deletes_documents_and_keeps_the_decision(
    settings: Settings, pool: Pool
) -> None:
    async with running_api(settings) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")
        await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )

        store = ReviewStore(pool)
        checkpointer = postgres_checkpointer(pool)
        purged = await purge_expired_documents(
            store, checkpointer, retention_days=1, now=utc_now() + timedelta(days=2)
        )
        again = await purge_expired_documents(
            store, checkpointer, retention_days=1, now=utc_now() + timedelta(days=2)
        )
        view = (await api.get(f"/v1/requests/{request_id}")).json()

    assert purged >= 1
    assert again == 0
    assert view["documents_purged"] is True
    assert view["score"]["tier"] == "low"
    assert view["decision"]["outcome"] == "approved"
    config: Any = {"configurable": {"thread_id": request_id}}
    assert await checkpointer.aget_tuple(config) is None


async def test_documents_can_be_uploaded_as_files(settings: Settings) -> None:
    body = submission()
    async with running_api(settings) as api:
        accepted = await api.post(
            "/v1/requests/upload",
            data={"request": json.dumps(body["request"])},
            files={
                "contract": ("contract.pdf", text_pdf("Liability is capped at fees paid.")),
                "security_summary": ("summary.txt", b"SOC 2 Type II, data hosted in the EU."),
            },
        )
        unusable = await api.post(
            "/v1/requests/upload",
            data={"request": json.dumps(body["request"])},
            files={
                "contract": ("contract.bin", b"\xff\xfe\x00binary"),
                "security_summary": ("summary.txt", b"Summary."),
            },
        )
        paused = await wait_for_status(api, accepted.json()["request_id"], "awaiting_decision")

    assert accepted.status_code == 202
    assert paused["status"] == "awaiting_decision"
    assert unusable.status_code == 422
    assert unusable.json()["title"] == "Unusable document"


async def test_documents_can_be_given_as_https_urls(settings: Settings) -> None:
    def vendor_site(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=text_pdf("Liability is capped."),
            headers={"content-type": "application/pdf"},
        )

    async def resolve(host: str) -> list[str]:
        return {"vendor.example": ["93.184.215.14"], "intranet.example": ["10.0.0.7"]}[host]

    fetcher = DocumentFetcher(
        timeout_s=5,
        max_bytes=100_000,
        max_redirects=0,
        resolve=resolve,
        transport=httpx.MockTransport(vendor_site),
    )
    request = json.dumps(submission()["request"])
    summary = {"security_summary": ("summary.txt", b"SOC 2 Type II.")}
    async with running_api(settings, fetcher=fetcher) as api:
        accepted = await api.post(
            "/v1/requests/upload",
            data={"request": request, "contract_url": "https://vendor.example/msa.pdf"},
            files=summary,
        )
        internal = await api.post(
            "/v1/requests/upload",
            data={"request": request, "contract_url": "https://intranet.example/msa.pdf"},
            files=summary,
        )
        neither = await api.post("/v1/requests/upload", data={"request": request}, files=summary)
        await wait_for_status(api, accepted.json()["request_id"], "awaiting_decision")

    assert accepted.status_code == 202
    assert internal.status_code == 422
    assert "non-public address" in internal.json()["detail"]
    assert neither.status_code == 422
    assert "not both or neither" in neither.json()["detail"]


async def test_oversized_body_is_refused(settings: Settings) -> None:
    body = submission()
    body["documents"]["contract_text"] = "x" * (settings.max_body_bytes + 1)

    async with running_api(settings) as api:
        response = await api.post("/v1/requests", json=body)

    assert response.status_code == 413


async def test_health_and_readiness(settings: Settings) -> None:
    async with running_api(settings) as api:
        health = await api.get("/healthz")
        ready = await api.get("/readyz")

    assert health.json() == {"status": "ok"}
    assert ready.json() == {"status": "ready"}


class BrokenParser:
    async def parse(self, request: VendorRequest) -> ParseResult:
        raise RuntimeError("parser crashed")


class BrokenRedactor:
    def redact(self, text: str, kind: TextKind) -> str:
        raise RuntimeError("redactor crashed")


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"parser": BrokenParser()}, "RuntimeError: parser crashed"),
        ({"redactor": BrokenRedactor()}, "RuntimeError: redactor crashed"),
    ],
)
async def test_unexpected_error_fails_the_request_with_its_reason(
    settings: Settings, override: dict[str, Any], reason: str
) -> None:
    async with running_api(settings, **override) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        failed = await wait_for_status(api, request_id, "failed")
        events = await api.get(f"/v1/requests/{request_id}/events")

    assert failed["decision"] is None
    assert event_types(events.text)[-1] == "run_failed"
    assert reason in events.text
