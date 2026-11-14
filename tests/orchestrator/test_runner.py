"""Redaction happens before the graph, so checkpoints never hold raw PII."""

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from tests.factories import vendor_request
from tests.orchestrator.conftest import REQUESTER, make_context
from vendorgate.domain import ReviewDocuments
from vendorgate.guardrails import PresidioRedactor
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.runner import start_review

RAW_PII = ("Jonas Berg", "jonas.berg@acme-mail.com", "+44 20 7946 0958")


async def test_checkpoints_hold_only_redacted_text(
    graph: ReviewGraph, checkpointer: InMemorySaver
) -> None:
    request = vendor_request(
        use_case="Shared boards for Jonas Berg's team; contact jonas.berg@acme-mail.com."
    )
    documents = ReviewDocuments(
        contract_text="1. Notices go to jonas.berg@acme-mail.com or +44 20 7946 0958.",
        security_summary="Encryption: AES-256 at rest.",
    )

    paused = await start_review(
        graph,
        caller=REQUESTER,
        request=request,
        documents=documents,
        redactor=PresidioRedactor(),
        context=make_context(),
    )

    assert "<EMAIL_ADDRESS>" in paused["documents"].contract_text
    assert "AES-256" in paused["documents"].security_summary
    config: RunnableConfig = {"configurable": {"thread_id": str(request.request_id)}}
    history = [repr(snapshot) async for snapshot in checkpointer.alist(config)]
    assert history
    for checkpoint in history:
        for value in RAW_PII:
            assert value not in checkpoint
