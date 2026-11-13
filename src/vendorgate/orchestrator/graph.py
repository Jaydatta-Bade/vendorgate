"""Wiring of the review graph. Topology must match docs/ARCHITECTURE.md (tested)."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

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


def build_graph(checkpointer: BaseCheckpointSaver[str] | None = None) -> ReviewGraph:
    """Compile the review graph.

    A checkpointer is required to pause at `approval`; Phase 3 passes the
    Postgres saver, tests pass an in-memory one.
    """
    builder = StateGraph(ReviewState, context_schema=ReviewContext, input_schema=ReviewInput)
    builder.add_node("intake", intake)
    builder.add_node("parse_request", parse_request)
    builder.add_node("contract_review", contract_review, input_schema=ReviewBranch)
    builder.add_node("policy_review", policy_review, input_schema=ReviewBranch)
    builder.add_node("ai_governance_review", ai_governance_review, input_schema=ReviewBranch)
    builder.add_node("aggregate", aggregate)
    builder.add_node("score", score)
    builder.add_node("approval", approval)
    builder.add_node("act", act)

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
