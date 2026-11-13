"""Starting and resuming a review thread.

These are the only entry points into the graph. Redaction happens here,
before `invoke`, because LangGraph checkpoints the input before the first
node runs; redacting inside the graph would leave raw PII in checkpoint
history.
"""

import asyncio
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from vendorgate.domain import Decision, ReviewDocuments, VendorRequest
from vendorgate.guardrails import PiiRedactor, TextKind
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph


async def start_review(
    graph: ReviewGraph,
    *,
    request: VendorRequest,
    documents: ReviewDocuments,
    redactor: PiiRedactor,
    context: ReviewContext,
) -> dict[str, Any]:
    """Redact the submission and run the graph until it pauses for approval.

    The thread id is the request id, so one request maps to one thread.
    """
    clean_request, clean_documents = await redact_submission(request, documents, redactor)
    return await graph.ainvoke(
        {"request": clean_request, "documents": clean_documents},
        config={"configurable": {"thread_id": str(request.request_id)}},
        context=context,
    )


class DecisionNotExpectedError(LookupError):
    """The request has no review waiting for a human decision."""


async def submit_decision(
    graph: ReviewGraph, *, decision: Decision, context: ReviewContext
) -> dict[str, Any]:
    """Resume a paused review with a human decision and run it to the end.

    LangGraph keeps a resume value with the checkpoint and replays it, so a
    decision is checked before it is sent: it is already a validated
    `Decision`, its request id names the thread, and that thread must be
    paused at `approval`.

    Raises:
        DecisionNotExpectedError: if the request is unknown, still running,
            or already decided.
    """
    config: RunnableConfig = {"configurable": {"thread_id": str(decision.request_id)}}
    snapshot = await graph.aget_state(config)
    if snapshot.next != ("approval",):
        raise DecisionNotExpectedError(f"request {decision.request_id} is not awaiting a decision")
    return await graph.ainvoke(
        Command(resume=decision.model_dump(mode="json")), config=config, context=context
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
