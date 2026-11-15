"""Wiring of the review graph. Topology must match docs/ARCHITECTURE.md (tested)."""

import functools
import inspect
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from opentelemetry import trace
from opentelemetry.trace import StatusCode

from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.nodes.aggregate import aggregate
from vendorgate.orchestrator.nodes.approval import act, approval
from vendorgate.orchestrator.nodes.intake import intake
from vendorgate.orchestrator.nodes.parse import fan_out, parse_request
from vendorgate.orchestrator.nodes.reviews import (
    REVIEW_NODES,
    ai_governance_review,
    contract_review,
    policy_review,
)
from vendorgate.orchestrator.nodes.score import score
from vendorgate.orchestrator.state import ReviewBranch, ReviewInput, ReviewState

type ReviewGraph = CompiledStateGraph[ReviewState, ReviewContext, ReviewInput, ReviewState]

_tracer = trace.get_tracer(__name__)


def build_graph(checkpointer: BaseCheckpointSaver[str] | None = None) -> ReviewGraph:
    """Compile the review graph.

    A checkpointer is required to pause at `approval`; Phase 3 passes the
    Postgres saver, tests pass an in-memory one.
    """
    builder = StateGraph(ReviewState, context_schema=ReviewContext, input_schema=ReviewInput)
    builder.add_node("intake", _traced("intake", intake))
    builder.add_node("parse_request", _traced("parse_request", parse_request))
    for name, review in (
        ("contract_review", contract_review),
        ("policy_review", policy_review),
        ("ai_governance_review", ai_governance_review),
    ):
        builder.add_node(name, _traced(name, review), input_schema=ReviewBranch)
    builder.add_node("aggregate", _traced("aggregate", aggregate))
    builder.add_node("score", _traced("score", score))
    builder.add_node("approval", _traced("approval", approval))
    builder.add_node("act", _traced("act", act))

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "parse_request")
    builder.add_conditional_edges("parse_request", fan_out, list(REVIEW_NODES))
    for node in REVIEW_NODES:
        builder.add_edge(node, "aggregate")
    builder.add_edge("aggregate", "score")
    builder.add_edge("score", "approval")
    builder.add_edge("approval", "act")
    builder.add_edge("act", END)
    return builder.compile(checkpointer=checkpointer)


def _traced[F: Callable[..., Any]](name: str, node: F) -> F:
    """Run `node` inside a span named after it.

    LangGraph has no OpenTelemetry support of its own. `functools.wraps`
    keeps the node's signature, which LangGraph reads to pass `runtime`.
    """
    if inspect.iscoroutinefunction(node):

        @functools.wraps(node)
        async def run_async(*args: Any, **kwargs: Any) -> Any:
            with _node_span(name):
                return await node(*args, **kwargs)

        return run_async  # type: ignore[return-value]

    @functools.wraps(node)
    def run(*args: Any, **kwargs: Any) -> Any:
        with _node_span(name):
            return node(*args, **kwargs)

    return run  # type: ignore[return-value]


@contextmanager
def _node_span(name: str) -> Iterator[None]:
    """A span for one node run. LangGraph's interrupt is an exception but not an error."""
    with _tracer.start_as_current_span(
        f"node {name}",
        attributes={"langgraph.node": name},
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield
        except GraphBubbleUp:
            span.set_attribute("langgraph.interrupted", True)
            raise
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(StatusCode.ERROR, str(exc)[:200])
            raise
