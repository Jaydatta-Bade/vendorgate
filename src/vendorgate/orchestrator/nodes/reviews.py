"""The three specialist review nodes, run in parallel."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

from langgraph.runtime import Runtime
from pydantic import ValidationError

from vendorgate.common.logging import get_logger
from vendorgate.domain import LLMUsage, ReviewKind
from vendorgate.guardrails import (
    SpecialistOutputError,
    Validated,
    validate_ai_governance,
    validate_contract_review,
    validate_policy_review,
)
from vendorgate.orchestrator import metrics
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.specialists import SpecialistError, SpecialistPayload
from vendorgate.orchestrator.state import ReviewBranch, StepFailure

log = get_logger(__name__)

# Node name -> review kind. Each node stores its result under its own name.
REVIEW_NODES = {
    "contract_review": ReviewKind.CONTRACT,
    "policy_review": ReviewKind.POLICY,
    "ai_governance_review": ReviewKind.AI_GOVERNANCE,
}


async def contract_review(
    state: ReviewBranch, *, runtime: Runtime[ReviewContext]
) -> dict[str, Any]:
    """Contract Risk review."""
    return await _review("contract_review", state, runtime.context, validate_contract_review)


async def policy_review(state: ReviewBranch, *, runtime: Runtime[ReviewContext]) -> dict[str, Any]:
    """Policy & Security review."""
    return await _review("policy_review", state, runtime.context, validate_policy_review)


async def ai_governance_review(
    state: ReviewBranch, *, runtime: Runtime[ReviewContext]
) -> dict[str, Any]:
    """AI Governance review against the framework packs."""
    return await _review("ai_governance_review", state, runtime.context, validate_ai_governance)


async def _review(
    node: str,
    branch: ReviewBranch,
    context: ReviewContext,
    validate: Callable[[SpecialistPayload], Validated[Any]],
) -> dict[str, Any]:
    """Call one specialist and validate its output.

    Timeouts, specialist errors and unusable payloads become a recorded
    failure; the request continues and the rules route it to a human.
    """
    kind = REVIEW_NODES[node]
    token = context.agent_tokens.for_agent(kind, branch["caller"])
    started = time.monotonic()
    try:
        async with asyncio.timeout(context.review_timeout_s):
            payload = await context.specialists.review(kind, branch["task"], token=token)
        validated = validate(payload)
    except TimeoutError:
        metrics.record_agent_call(kind, time.monotonic() - started, ok=False)
        return _failed(node, f"no response within {context.review_timeout_s:g}s")
    except (SpecialistError, SpecialistOutputError) as exc:
        metrics.record_agent_call(kind, time.monotonic() - started, ok=False)
        return _failed(node, f"{type(exc).__name__}: {exc}")

    elapsed = time.monotonic() - started
    metrics.record_agent_call(kind, elapsed, ok=True)
    if validated.dropped:
        log.warning("review_findings_dropped", review=str(kind), dropped=validated.dropped)
    usage = _usage(node, payload.get("usage"), elapsed)
    return {
        node: validated.value,
        "dropped_findings": validated.dropped,
        "usage": [usage] if usage else [],
    }


def _usage(node: str, raw: object, elapsed: float) -> LLMUsage | None:
    """The agent's reported usage, if it sent a valid one.

    Usage feeds cost reporting only, so a missing or malformed block is
    logged and the review goes on.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        log.warning("agent_usage_invalid", step=node, reason="not an object")
        return None
    try:
        return LLMUsage.model_validate(raw | {"step": node, "duration_s": elapsed})
    except ValidationError as exc:
        log.warning("agent_usage_invalid", step=node, reason=f"{exc.error_count()} errors")
        return None


def _failed(node: str, reason: str) -> dict[str, Any]:
    log.warning("review_failed", step=node, reason=reason)
    return {"failures": [StepFailure(step=node, reason=reason[:500])]}
