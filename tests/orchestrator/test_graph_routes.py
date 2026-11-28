"""End-to-end runs of the compiled graph with stub specialists and a fake parser."""

import asyncio
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from pydantic import ValidationError

from tests.factories import finding, governance_finding
from tests.orchestrator.conftest import (
    REQUESTER,
    FakeParser,
    IdentityRedactor,
    RecordingRecorder,
    RecordingSpecialists,
    approve,
    make_context,
)
from vendorgate.domain import (
    DecisionOutcome,
    Framework,
    Recommendation,
    ReviewFinding,
    ReviewKind,
    ReviewTask,
    RiskTier,
    Severity,
)
from vendorgate.orchestrator import runner
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.runner import (
    DecisionNotExpectedError,
    IncompatibleGraphVersionError,
    start_review,
    submit_decision,
)
from vendorgate.orchestrator.specialists import SpecialistError, SpecialistPayload
from vendorgate.orchestrator.state import GRAPH_VERSION
from vendorgate.packs import VendorPack, load_vendor_pack


def governance(level: str, *findings: ReviewFinding) -> SpecialistPayload:
    return {
        "ai_risk_level": level,
        "results": [
            {
                "framework": str(framework),
                "summary": "Assessed.",
                "findings": [
                    f.model_dump(mode="json") for f in findings if f.framework is framework
                ],
            }
            for framework in Framework
        ],
    }


async def run(graph: ReviewGraph, pack: VendorPack, context: ReviewContext) -> dict[str, Any]:
    return await start_review(
        graph,
        caller=REQUESTER,
        request=pack.request,
        documents=pack.documents,
        redactor=IdentityRedactor(),
        context=context,
    )


def paused_score(result: dict[str, Any]) -> dict[str, Any]:
    (pending,) = result["__interrupt__"]
    score: dict[str, Any] = pending.value["score"]
    return score


async def test_clean_request_pauses_for_approval_then_completes(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()

    paused = await run(graph, pack, context)

    assert paused_score(paused)["tier"] == RiskTier.LOW
    assert paused_score(paused)["recommendation"] == Recommendation.APPROVE
    assert paused["decision"] is None
    assert paused["graph_version"] == GRAPH_VERSION

    done = await submit_decision(graph, decision=approve(pack.request), context=context)

    assert done["decision"].outcome is DecisionOutcome.APPROVED
    config: RunnableConfig = {"configurable": {"thread_id": str(pack.request.request_id)}}
    assert (await graph.aget_state(config)).next == ()


async def test_each_specialist_gets_only_its_task(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    specialists = RecordingSpecialists()

    await run(graph, pack, make_context(specialists=specialists))

    assert set(specialists.tasks) == set(ReviewKind) - {ReviewKind.INTAKE}
    task = specialists.tasks[ReviewKind.CONTRACT]
    assert isinstance(task, ReviewTask)
    assert task.request.request_id == pack.request.request_id
    assert task.parsed is not None
    assert specialists.tokens == {
        kind: f"{kind}:{REQUESTER.sub}" for kind in set(ReviewKind) - {ReviewKind.INTAKE}
    }


async def test_high_risk_ai_use_scores_high(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("hirelens")
    oversight = governance_finding(Framework.EU_AI_ACT, severity=Severity.MEDIUM)
    specialists = RecordingSpecialists({ReviewKind.AI_GOVERNANCE: governance("high", oversight)})

    paused = await run(graph, pack, make_context(specialists=specialists))

    assert paused_score(paused)["tier"] == RiskTier.HIGH
    assert paused_score(paused)["recommendation"] == Recommendation.MANUAL_REVIEW
    assert paused["findings"] == [oversight]


async def test_prohibited_ai_use_is_blocked_and_still_reaches_a_human(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("moodpulse")
    specialists = RecordingSpecialists({ReviewKind.AI_GOVERNANCE: governance("prohibited")})
    context = make_context(specialists=specialists)

    paused = await run(graph, pack, context)

    assert paused_score(paused)["tier"] == RiskTier.BLOCKED
    assert paused_score(paused)["recommendation"] == Recommendation.REJECT
    rejection = approve(pack.request, outcome=DecisionOutcome.REJECTED, comment="Prohibited use.")
    done = await submit_decision(graph, decision=rejection, context=context)
    assert done["decision"].outcome is DecisionOutcome.REJECTED


async def test_failed_specialist_routes_to_manual_review(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    specialists = RecordingSpecialists({ReviewKind.POLICY: SpecialistError("agent unavailable")})

    paused = await run(graph, pack, make_context(specialists=specialists))

    assert paused_score(paused)["recommendation"] == Recommendation.MANUAL_REVIEW
    (failure,) = paused["failures"]
    assert failure.step == "policy_review"
    assert "agent unavailable" in failure.reason
    assert paused["policy_review"] is None
    assert paused["contract_review"] is not None


async def test_slow_specialist_times_out_without_blocking_the_others(graph: ReviewGraph) -> None:
    class SlowContract(RecordingSpecialists):
        async def review(
            self, kind: ReviewKind, task: ReviewTask, *, token: str
        ) -> SpecialistPayload:
            if kind is ReviewKind.CONTRACT:
                await asyncio.sleep(5)
            return await super().review(kind, task, token=token)

    pack = load_vendor_pack("tallyboard")
    context = make_context(specialists=SlowContract(), review_timeout_s=0.05)

    paused = await run(graph, pack, context)

    (failure,) = paused["failures"]
    assert failure.step == "contract_review"
    assert "no response within 0.05s" in failure.reason
    assert paused["ai_governance_review"] is not None


async def test_malformed_governance_output_is_a_failed_review(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    specialists = RecordingSpecialists({ReviewKind.AI_GOVERNANCE: {"results": []}})

    paused = await run(graph, pack, make_context(specialists=specialists))

    assert [f.step for f in paused["failures"]] == ["ai_governance_review"]
    assert paused_score(paused)["recommendation"] == Recommendation.MANUAL_REVIEW


async def test_uncited_findings_are_dropped_and_counted(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    uncited = finding().model_dump(mode="json")
    del uncited["citation"]
    payload = {"findings": [finding().model_dump(mode="json"), uncited]}
    specialists = RecordingSpecialists({ReviewKind.CONTRACT: payload})

    paused = await run(graph, pack, make_context(specialists=specialists))

    assert paused["dropped_findings"] == 1
    assert len(paused["findings"]) == 1


async def test_parse_failure_is_recorded_and_reviews_still_run(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    specialists = RecordingSpecialists()
    context = make_context(parser=FakeParser(error="model refused"), specialists=specialists)

    paused = await run(graph, pack, context)

    assert [f.step for f in paused["failures"]] == ["parse_request"]
    assert specialists.tasks[ReviewKind.CONTRACT].parsed is None
    assert paused_score(paused)["recommendation"] == Recommendation.MANUAL_REVIEW


async def test_injection_in_vendor_documents_routes_to_manual_review(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("swiftsign")

    paused = await run(graph, pack, make_context())

    score = paused_score(paused)
    assert score["tier"] == RiskTier.HIGH
    assert score["recommendation"] == Recommendation.MANUAL_REVIEW
    assert all(f.review is ReviewKind.INTAKE for f in paused["findings"])
    assert len(paused["findings"]) >= 4


async def test_findings_are_ordered_most_severe_first(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    low = finding(severity=Severity.LOW)
    critical = finding(severity=Severity.CRITICAL, category=finding().category)
    payload = {"findings": [low.model_dump(mode="json"), critical.model_dump(mode="json")]}
    specialists = RecordingSpecialists({ReviewKind.CONTRACT: payload})

    paused = await run(graph, pack, make_context(specialists=specialists))

    assert paused["findings"] == [critical, low]


async def test_decision_is_refused_unless_the_review_awaits_one(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()
    unknown = approve(load_vendor_pack("quillsync").request)

    with pytest.raises(DecisionNotExpectedError, match="not awaiting a decision"):
        await submit_decision(graph, decision=unknown, context=context)

    await run(graph, pack, context)
    await submit_decision(graph, decision=approve(pack.request), context=context)
    with pytest.raises(DecisionNotExpectedError, match="not awaiting a decision"):
        await submit_decision(graph, decision=approve(pack.request), context=context)


async def test_approval_node_rejects_a_decision_for_another_request(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()
    await run(graph, pack, context)
    config: RunnableConfig = {"configurable": {"thread_id": str(pack.request.request_id)}}
    stray = approve(load_vendor_pack("quillsync").request).model_dump(mode="json")

    with pytest.raises(ValueError, match="is for request"):
        await graph.ainvoke(Command(resume=stray), config=config, context=context)

    snapshot = await graph.aget_state(config)
    assert snapshot.next == ("approval",)
    assert snapshot.values["decision"] is None


async def test_approval_node_rejects_an_unexplained_rejection(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()
    await run(graph, pack, context)
    config: RunnableConfig = {"configurable": {"thread_id": str(pack.request.request_id)}}
    unexplained = {
        "request_id": str(pack.request.request_id),
        "outcome": "rejected",
        "approver": "lena.approver@halden.example",
    }

    with pytest.raises(ValidationError, match="rejection needs a comment"):
        await graph.ainvoke(Command(resume=unexplained), config=config, context=context)

    assert (await graph.aget_state(config)).values["decision"] is None


async def test_act_records_the_decision_with_what_produced_it(graph: ReviewGraph) -> None:
    pack = load_vendor_pack("tallyboard")
    recorder = RecordingRecorder()
    context = make_context(recorder=recorder)
    await run(graph, pack, context)

    decision = approve(pack.request)
    await submit_decision(graph, decision=decision, context=context)

    recorded, score, versions = recorder.decisions[pack.request.request_id]
    assert recorded == decision
    assert score.tier is RiskTier.LOW
    assert versions == {
        "llm_model": "test-model",
        "parse_prompt": "v1",
        "graph": GRAPH_VERSION,
        "rules": score.rules_version,
    }


async def test_run_paused_under_a_resumable_older_version_completes(
    graph: ReviewGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()
    await run(graph, pack, context)
    # The next release bumps the version and still lists this one.
    monkeypatch.setattr(runner, "RESUMABLE_GRAPH_VERSIONS", frozenset({GRAPH_VERSION, "next"}))

    done = await submit_decision(graph, decision=approve(pack.request), context=context)

    assert done["decision"].outcome is DecisionOutcome.APPROVED


async def test_run_paused_under_a_dropped_version_is_not_resumed(
    graph: ReviewGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()
    await run(graph, pack, context)
    monkeypatch.setattr(runner, "RESUMABLE_GRAPH_VERSIONS", frozenset({"next"}))

    with pytest.raises(IncompatibleGraphVersionError, match=f"graph version '{GRAPH_VERSION}'"):
        await submit_decision(graph, decision=approve(pack.request), context=context)

    config: RunnableConfig = {"configurable": {"thread_id": str(pack.request.request_id)}}
    assert (await graph.aget_state(config)).next == ("approval",)
