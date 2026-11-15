"""Request parsing and the fan-out to the three reviews."""

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

from vendorgate.common.logging import get_logger
from vendorgate.domain import ReviewTask
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.nodes.reviews import REVIEW_NODES
from vendorgate.orchestrator.parsing import RequestParseError
from vendorgate.orchestrator.state import ReviewState, StepFailure

log = get_logger(__name__)


async def parse_request(state: ReviewState, *, runtime: Runtime[ReviewContext]) -> dict[str, Any]:
    """Read the request's free text with one LLM call.

    A failure is recorded rather than raised: the reviews can still run on
    the structured request, and the rules send the result to a human.
    """
    try:
        result = await runtime.context.parser.parse(state["request"])
    except RequestParseError as exc:
        log.warning("parse_request_failed", error=str(exc))
        return {"failures": [StepFailure(step="parse_request", reason=str(exc)[:500])]}
    return {"parsed": result.parsed, "usage": [result.usage] if result.usage else []}


def fan_out(state: ReviewState) -> list[Send]:
    """Send each review only its `ReviewTask` and caller, not the whole state."""
    task = ReviewTask(
        request=state["request"], documents=state["documents"], parsed=state["parsed"]
    )
    return [Send(node, {"task": task, "caller": state["caller"]}) for node in REVIEW_NODES]
