from collections.abc import Mapping
from typing import Any
from uuid import UUID

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from vendorgate.domain import (
    Decision,
    DecisionOutcome,
    ParsedRequest,
    ReviewKind,
    ReviewTask,
    RiskScore,
    VendorRequest,
)
from vendorgate.guardrails import TextKind
from vendorgate.orchestrator.checkpoint import checkpoint_serializer
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph, build_graph
from vendorgate.orchestrator.parsing import RequestParseError
from vendorgate.orchestrator.specialists import SpecialistPayload, StubSpecialistClient

PARSED = ParsedRequest(summary="Parsed for tests.", automated_decisions_about_people=False)


class FakeParser:
    """Returns a fixed parse, or fails like the real parser does."""

    def __init__(self, error: str | None = None) -> None:
        self._error = error

    async def parse(self, request: VendorRequest) -> ParsedRequest:
        if self._error:
            raise RequestParseError(self._error)
        return PARSED


class RecordingRecorder:
    """Keeps recorded decisions in memory, idempotently like the real store."""

    def __init__(self) -> None:
        self.decisions: dict[UUID, tuple[Decision, RiskScore, dict[str, str]]] = {}

    async def record_decision(
        self, decision: Decision, score: RiskScore, versions: Mapping[str, str]
    ) -> None:
        self.decisions.setdefault(decision.request_id, (decision, score, dict(versions)))


class IdentityRedactor:
    """Leaves text alone; PII behaviour is covered with the real redactor."""

    def redact(self, text: str, kind: TextKind) -> str:
        return text


class RecordingSpecialists(StubSpecialistClient):
    """Stub that also records the tasks it received."""

    def __init__(
        self, outcomes: Mapping[ReviewKind, SpecialistPayload | Exception] | None = None
    ) -> None:
        super().__init__(outcomes)
        self.tasks: dict[ReviewKind, ReviewTask] = {}

    async def review(self, kind: ReviewKind, task: ReviewTask) -> SpecialistPayload:
        self.tasks[kind] = task
        return await super().review(kind, task)


def make_context(
    *,
    specialists: Any = None,
    parser: Any = None,
    recorder: Any = None,
    review_timeout_s: float = 5.0,
) -> ReviewContext:
    return ReviewContext(
        parser=parser or FakeParser(),
        specialists=specialists or RecordingSpecialists(),
        recorder=recorder or RecordingRecorder(),
        review_timeout_s=review_timeout_s,
        policy_currency="EUR",
        versions={"llm_model": "test-model", "parse_prompt": "v1"},
    )


def approve(request: VendorRequest, **overrides: Any) -> Decision:
    fields: dict[str, Any] = {
        "request_id": request.request_id,
        "outcome": DecisionOutcome.APPROVED,
        "approver": "lena.approver@halden.example",
    }
    return Decision(**(fields | overrides))


@pytest.fixture
def checkpointer() -> InMemorySaver:
    return InMemorySaver(serde=checkpoint_serializer())


@pytest.fixture
def graph(checkpointer: InMemorySaver) -> ReviewGraph:
    return build_graph(checkpointer)
