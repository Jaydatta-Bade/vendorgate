"""Starting and resuming a review thread.

These are the only entry points into the graph. Redaction happens here,
before the graph runs, because LangGraph checkpoints the input before the
first node; redacting inside the graph would leave raw PII in checkpoint
history. The API's worker streams the same inputs (`review_input`,
`decision_command`) to report progress; `start_review` and
`submit_decision` run them to the next pause in one call.
"""

import asyncio
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from vendorgate.domain import Caller, Decision, ReviewDocuments, VendorRequest
from vendorgate.guardrails import PiiRedactor, TextKind
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.state import RESUMABLE_GRAPH_VERSIONS, ReviewInput


class DecisionNotExpectedError(LookupError):
    """The request has no review waiting for a human decision."""


class IncompatibleGraphVersionError(RuntimeError):
    """The paused run started under a graph version this code cannot resume (ADR-0011)."""


def thread_config(request_id: UUID) -> RunnableConfig:
    """Config naming a request's thread. One request maps to one thread."""
    return {"configurable": {"thread_id": str(request_id)}}


async def review_input(
    caller: Caller, request: VendorRequest, documents: ReviewDocuments, redactor: PiiRedactor
) -> ReviewInput:
    """Graph input for a new review, with PII already replaced."""
    clean_request, clean_documents = await redact_submission(request, documents, redactor)
    return {"caller": caller, "request": clean_request, "documents": clean_documents}


async def decision_command(graph: ReviewGraph, decision: Decision) -> Command[Any]:
    """Validate that a decision can resume its thread, and build the resume command.

    LangGraph keeps a resume value with the checkpoint and replays it, so a
    decision is checked before it is sent: it is already a validated
    `Decision`, its request id names the thread, that thread must be paused
    at `approval`, and the run must have started under a resumable version.

    Raises:
        DecisionNotExpectedError: if the request is unknown, still running,
            or already decided.
        IncompatibleGraphVersionError: if the run predates the versions this
            code can resume.
    """
    snapshot = await graph.aget_state(thread_config(decision.request_id))
    if snapshot.next != ("approval",):
        raise DecisionNotExpectedError(f"request {decision.request_id} is not awaiting a decision")
    version = snapshot.values.get("graph_version")
    if version not in RESUMABLE_GRAPH_VERSIONS:
        raise IncompatibleGraphVersionError(
            f"request {decision.request_id} started under graph version {version!r}; "
            f"this release resumes {sorted(RESUMABLE_GRAPH_VERSIONS)}"
        )
    return Command(resume=decision.model_dump(mode="json"))


async def start_review(
    graph: ReviewGraph,
    *,
    caller: Caller,
    request: VendorRequest,
    documents: ReviewDocuments,
    redactor: PiiRedactor,
    context: ReviewContext,
) -> dict[str, Any]:
    """Redact the submission and run the graph until it pauses for approval."""
    return await graph.ainvoke(
        await review_input(caller, request, documents, redactor),
        config=thread_config(request.request_id),
        context=context,
    )


async def submit_decision(
    graph: ReviewGraph, *, decision: Decision, context: ReviewContext
) -> dict[str, Any]:
    """Resume a paused review with a human decision and run it to the end.

    Raises:
        DecisionNotExpectedError: see `decision_command`.
        IncompatibleGraphVersionError: see `decision_command`.
    """
    return await graph.ainvoke(
        await decision_command(graph, decision),
        config=thread_config(decision.request_id),
        context=context,
    )


async def redact_submission(
    request: VendorRequest, documents: ReviewDocuments, redactor: PiiRedactor
) -> tuple[VendorRequest, ReviewDocuments]:
    """Return copies of the request and documents with PII replaced.

    Presidio is CPU-bound and synchronous, so each call runs in a thread.
    Revalidating keeps the models' length limits true after redaction.
    """
    use_case = await asyncio.to_thread(redactor.redact, request.use_case, TextKind.FREE_TEXT)
    contract = await asyncio.to_thread(
        redactor.redact, documents.contract_text, TextKind.VENDOR_DOCUMENT
    )
    security = await asyncio.to_thread(
        redactor.redact, documents.security_summary, TextKind.VENDOR_DOCUMENT
    )
    clean_request = VendorRequest.model_validate(request.model_dump() | {"use_case": use_case})
    clean_documents = ReviewDocuments(contract_text=contract, security_summary=security)
    return clean_request, clean_documents
