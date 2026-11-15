"""What a review run reports: usage in state, node spans, and metrics."""

from typing import Any

from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tests.orchestrator.conftest import PARSE_USAGE, approve, make_context
from tests.orchestrator.test_graph_routes import run
from vendorgate.common.cost import ModelPrice
from vendorgate.domain import LLMUsage, ReviewKind
from vendorgate.orchestrator import metrics
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.runner import submit_decision
from vendorgate.orchestrator.specialists import StubSpecialistClient, empty_payload
from vendorgate.orchestrator.state import StepFailure
from vendorgate.packs import load_vendor_pack

AGENT_USAGE = {"model": "agent-model", "llm_calls": 2, "input_tokens": 900, "output_tokens": 300}


def with_usage(kind: ReviewKind, usage: object) -> dict[str, Any]:
    return dict(empty_payload(kind)) | {"usage": usage}


async def test_usage_from_the_parser_and_each_agent_is_kept_in_state(graph: ReviewGraph) -> None:
    specialists = StubSpecialistClient(
        {
            ReviewKind.CONTRACT: with_usage(ReviewKind.CONTRACT, AGENT_USAGE),
            ReviewKind.POLICY: with_usage(ReviewKind.POLICY, {"model": "agent-model"}),
            ReviewKind.AI_GOVERNANCE: with_usage(ReviewKind.AI_GOVERNANCE, "not an object"),
        }
    )
    pack = load_vendor_pack("tallyboard")

    await run(graph, pack, make_context(specialists=specialists))
    state = await graph.aget_state({"configurable": {"thread_id": str(pack.request.request_id)}})

    usage = {u.step: u for u in state.values["usage"]}
    # Malformed usage is dropped; the reviews themselves still count.
    assert set(usage) == {"parse_request", "contract_review"}
    assert usage["parse_request"] == PARSE_USAGE
    assert usage["contract_review"].output_tokens == 300
    assert usage["contract_review"].duration_s >= 0
    assert state.values["failures"] == []


async def test_each_node_runs_in_a_span_and_the_interrupt_is_not_an_error(
    graph: ReviewGraph, spans: InMemorySpanExporter
) -> None:
    pack = load_vendor_pack("tallyboard")
    context = make_context()

    await run(graph, pack, context)
    await submit_decision(graph, decision=approve(pack.request), context=context)

    nodes = [s for s in spans.get_finished_spans() if s.name.startswith("node ")]
    names = {s.name for s in nodes}
    assert {"node intake", "node parse_request", "node policy_review", "node act"} <= names
    interrupted = [s for s in nodes if (s.attributes or {}).get("langgraph.interrupted")]
    assert [s.name for s in interrupted] == ["node approval"]
    assert all(s.status.is_ok for s in nodes)


def points(reader: InMemoryMetricReader, name: str) -> list[Any]:
    data = reader.get_metrics_data()
    assert data is not None
    return [
        point
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if metric.name == name
        for point in metric.data.data_points
    ]


def test_review_metrics_count_tokens_cost_and_failures(metric_reader: InMemoryMetricReader) -> None:
    usage = [
        LLMUsage(
            step="metrics_step",
            model="metrics-priced",
            llm_calls=1,
            input_tokens=1_000,
            output_tokens=100,
            duration_s=1.0,
        ),
        LLMUsage(
            step="metrics_step",
            model="metrics-unpriced",
            llm_calls=1,
            input_tokens=10,
            output_tokens=10,
            duration_s=1.0,
        ),
    ]
    prices = {"metrics-priced": ModelPrice(input_usd_per_mtok=1, output_usd_per_mtok=10)}

    metrics.record_review(
        seconds=12.0,
        outcome="awaiting_decision",
        usage=usage,
        failures=[StepFailure(step="metrics_failed_step", reason="down")],
        dropped_findings=0,
        prices=prices,
    )

    tokens = {
        (p.attributes["model"], p.attributes["direction"]): p.value
        for p in points(metric_reader, "vendorgate.llm.tokens")
        if p.attributes["step"] == "metrics_step"
    }
    assert tokens[("metrics-priced", "input")] == 1_000
    assert tokens[("metrics-priced", "output")] == 100
    (cost,) = [
        p
        for p in points(metric_reader, "vendorgate.llm.cost_usd")
        if p.attributes["step"] == "metrics_step"
    ]
    assert cost.value == 0.002
    (unpriced,) = [
        p
        for p in points(metric_reader, "vendorgate.llm.unpriced_steps")
        if p.attributes["model"] == "metrics-unpriced"
    ]
    assert unpriced.value == 1
    failed = [
        p
        for p in points(metric_reader, "vendorgate.review.failed_steps")
        if p.attributes["step"] == "metrics_failed_step"
    ]
    assert [p.value for p in failed] == [1]
    degraded = [
        p
        for p in points(metric_reader, "vendorgate.review.duration")
        if p.attributes == {"outcome": "awaiting_decision", "degraded": True}
    ]
    assert degraded
    assert degraded[0].count >= 1
