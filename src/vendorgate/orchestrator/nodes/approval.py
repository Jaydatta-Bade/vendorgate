"""Human-in-the-loop approval and the step that records the decision."""

from typing import Any

from langgraph.types import interrupt

from vendorgate.common.logging import get_logger
from vendorgate.domain import Decision
from vendorgate.orchestrator.state import ReviewState

log = get_logger(__name__)


def approval(state: ReviewState) -> dict[str, Any]:
    """Pause until a human decides, then validate the decision.

    The payload is what an approver UI shows. The resume value is checked
    again here as defence in depth, but callers must validate first (see
    `runner.submit_decision`): LangGraph stores the resume value with the
    checkpoint, so a rejected value would be replayed on the next resume.
    """
    request, score = state["request"], state["score"]
    if score is None:
        raise RuntimeError("approval reached without a score")
    raw = interrupt(
        {
            "request_id": str(request.request_id),
            "vendor_name": request.vendor_name,
            "product_name": request.product_name,
            "score": score.model_dump(mode="json"),
            "findings": [f.model_dump(mode="json") for f in state["findings"]],
            "failures": [f.model_dump(mode="json") for f in state["failures"]],
        }
    )
    decision = Decision.model_validate(raw)
    if decision.request_id != request.request_id:
        raise ValueError(f"decision is for request {decision.request_id}, not {request.request_id}")
    return {"decision": decision}


def act(state: ReviewState) -> dict[str, Any]:
    """Record the human decision.

    Only reachable after `approval` returned a valid decision. Phase 3 adds
    the append-only audit write in the same transaction.
    """
    decision = state["decision"]
    if decision is None:
        raise RuntimeError("act reached without a decision")
    log.info(
        "decision_recorded",
        request_id=str(decision.request_id),
        outcome=str(decision.outcome),
        approver=decision.approver,
    )
    return {}
