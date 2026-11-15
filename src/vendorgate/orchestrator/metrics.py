"""OpenTelemetry metrics for reviews. Names, units and SLOs are in docs/OBSERVABILITY.md.

Instruments come from the global meter provider; until telemetry is set up
(or when it is off) they record nothing. Attributes are kept to small, fixed
sets so the series count stays bounded: no request or user ids.
"""

from collections.abc import Mapping, Sequence

from opentelemetry import metrics

from vendorgate.common.cost import ModelPrice, usage_cost_usd
from vendorgate.domain import LLMUsage, ReviewKind
from vendorgate.orchestrator.state import StepFailure

# Seconds; reviews take tens of seconds, single agents a few.
_DURATION_BUCKETS = [0.5, 1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180]

_meter = metrics.get_meter("vendorgate.orchestrator")
_review_duration = _meter.create_histogram(
    "vendorgate.review.duration",
    unit="s",
    description="Time from admission to the approval pause, or to failure.",
    explicit_bucket_boundaries_advisory=_DURATION_BUCKETS,
)
_agent_duration = _meter.create_histogram(
    "vendorgate.agent.duration",
    unit="s",
    description="Time for one specialist review call, including the retry.",
    explicit_bucket_boundaries_advisory=_DURATION_BUCKETS,
)
_llm_tokens = _meter.create_counter(
    "vendorgate.llm.tokens", unit="{token}", description="LLM tokens by step and direction."
)
_llm_cost = _meter.create_counter(
    "vendorgate.llm.cost_usd", unit="{USD}", description="LLM list-price cost by step."
)
_unpriced = _meter.create_counter(
    "vendorgate.llm.unpriced_steps",
    description="Steps whose model has no price in settings, so their cost is missing.",
)
_failed_steps = _meter.create_counter(
    "vendorgate.review.failed_steps", description="Review steps that failed, by step."
)
_dropped_findings = _meter.create_counter(
    "vendorgate.findings.dropped", description="Findings dropped by the output guardrail."
)


def record_agent_call(kind: ReviewKind, seconds: float, *, ok: bool) -> None:
    """One specialist call, successful or not."""
    _agent_duration.record(seconds, {"review": str(kind), "outcome": "ok" if ok else "failed"})


def record_review(
    *,
    seconds: float,
    outcome: str,
    usage: Sequence[LLMUsage],
    failures: Sequence[StepFailure],
    dropped_findings: int,
    prices: Mapping[str, ModelPrice],
) -> None:
    """A review that reached the approval pause or failed."""
    _review_duration.record(seconds, {"outcome": outcome, "degraded": bool(failures)})
    for step in usage:
        attributes = {"step": step.step, "model": step.model}
        _llm_tokens.add(step.input_tokens, attributes | {"direction": "input"})
        _llm_tokens.add(step.output_tokens, attributes | {"direction": "output"})
        cost = usage_cost_usd(step, prices)
        if cost is None:
            _unpriced.add(1, attributes)
        else:
            _llm_cost.add(cost, attributes)
    for failure in failures:
        _failed_steps.add(1, {"step": failure.step})
    if dropped_findings:
        _dropped_findings.add(dropped_findings)
