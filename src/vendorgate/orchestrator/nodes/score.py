"""Deterministic scoring node."""

from typing import Any

from langgraph.runtime import Runtime

from vendorgate.common.logging import get_logger
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.rules import score_request
from vendorgate.orchestrator.state import ReviewState

log = get_logger(__name__)


def score(state: ReviewState, *, runtime: Runtime[ReviewContext]) -> dict[str, Any]:
    """Apply the rules to the merged findings (ADR-0002)."""
    governance = state["ai_governance_review"]
    result = score_request(
        findings=state["findings"],
        failed_steps=[f.step for f in state["failures"]],
        ai_risk_level=governance.ai_risk_level if governance else None,
        currency=state["request"].currency,
        policy_currency=runtime.context.policy_currency,
    )
    log.info(
        "request_scored",
        request_id=str(state["request"].request_id),
        tier=str(result.tier),
        recommendation=str(result.recommendation),
        rules_version=result.rules_version,
    )
    return {"score": result}
