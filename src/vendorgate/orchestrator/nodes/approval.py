"""Human-in-the-loop approval and the step that records the decision."""

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from vendorgate.common.logging import get_logger
from vendorgate.domain import Decision
from vendorgate.orchestrator.context import ReviewContext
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


async def act(state: ReviewState, *, runtime: Runtime[ReviewContext]) -> dict[str, Any]:
    """Record the human decision with its audit entry in one transaction.

    Only reachable after `approval` returned a valid decision. The recorder
    is idempotent, so replaying this step after a crash writes nothing twice.
    """
    decision, score = state["decision"], state["score"]
    if decision is None or score is None:
        raise RuntimeError("act reached without a decision and score")
    versions = {
        **runtime.context.versions,
        "graph": state["graph_version"],
        "rules": score.rules_version,
    }
    await runtime.context.recorder.record_decision(decision, score, versions)
    log.info(
        "decision_recorded",
        request_id=str(decision.request_id),
        outcome=str(decision.outcome),
        approver=decision.approver,
    )
    return {}
