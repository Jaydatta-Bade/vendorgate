"""What a review run reports through the real API: its trace, user and MLflow run."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tests.integration.conftest import (
    APPROVAL,
    REQUESTER,
    as_approver,
    running_api,
    submission,
    wait_for_status,
)
from tests.pdfs import text_pdf
from vendorgate.common.config import Settings
from vendorgate.domain import DecisionOutcome, LLMUsage, RiskScore
from vendorgate.orchestrator.state import StepFailure


class RecordingRunLog:
    def __init__(self) -> None:
        self.reviews: list[dict[str, Any]] = []
        self.decisions: list[tuple[UUID, DecisionOutcome]] = []

    async def review_paused(
        self,
        request_id: UUID,
        *,
        seconds: float,
        score: RiskScore | None,
        usage: Sequence[LLMUsage],
        failures: Sequence[StepFailure],
        dropped_findings: int,
        tags: Mapping[str, str],
    ) -> None:
        self.reviews.append(
            {"request_id": request_id, "score": score, "usage": usage, "tags": dict(tags)}
        )

    async def decision_recorded(self, request_id: UUID, outcome: DecisionOutcome) -> None:
        self.decisions.append((request_id, outcome))


async def test_a_review_run_is_traced_as_the_user_and_logged_once(
    settings: Settings, spans: InMemorySpanExporter
) -> None:
    run_log = RecordingRunLog()
    async with running_api(settings, run_log=run_log) as api:
        request_id = (await api.post("/v1/requests", json=submission())).json()["request_id"]
        await wait_for_status(api, request_id, "awaiting_decision")
        await api.post(
            f"/v1/requests/{request_id}/decision", json=APPROVAL, headers=as_approver(settings)
        )

    finished = spans.get_finished_spans()
    runs = [s for s in finished if s.name == "review"]
    first = next(s for s in runs if (s.attributes or {}).get("user.id") == REQUESTER)
    assert first.context is not None
    assert (first.attributes or {})["vendorgate.request_id"] == request_id
    nodes = {
        s.name
        for s in finished
        if s.context is not None and s.context.trace_id == first.context.trace_id
    }
    assert {"node intake", "node parse_request", "node score", "node approval"} <= nodes

    (review,) = run_log.reviews
    assert str(review["request_id"]) == request_id
    assert review["score"] is not None
    assert [u.step for u in review["usage"]] == ["parse_request"]
    assert review["tags"]["vendorgate.outcome"] == "awaiting_decision"
    assert review["tags"]["vendorgate.graph_version"] == "3"
    assert run_log.decisions == [(UUID(request_id), DecisionOutcome.APPROVED)]


@pytest.mark.filterwarnings("ignore::ResourceWarning")
async def test_blocking_work_stays_off_the_event_loop(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # In debug mode asyncio logs every callback that holds the loop longer
    # than this; PDF parsing and Presidio must run in threads instead.
    loop = asyncio.get_running_loop()
    loop.set_debug(True)
    loop.slow_callback_duration = 0.25
    body = submission()
    try:
        async with running_api(settings, redactor=None) as api:
            accepted = await api.post(
                "/v1/requests/upload",
                data={"request": json.dumps(body["request"])},
                files={
                    "contract": ("contract.pdf", text_pdf(*["Liability is capped. " * 80] * 20)),
                    "security_summary": ("summary.txt", b"Contact Lena Fischer, SOC 2 Type II."),
                },
            )
            await wait_for_status(api, accepted.json()["request_id"], "awaiting_decision")
    finally:
        loop.set_debug(False)

    assert accepted.status_code == 202
    assert "Executing <" not in capsys.readouterr().out
