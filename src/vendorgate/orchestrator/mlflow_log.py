"""One MLflow run per review: cost, tokens and latency per step, with versions as tags.

Logging is best-effort and runs off the event loop (the MLflow client is
blocking). A tracking server that is down costs a warning, never a review.
Runs are found again by their `vendorgate.request_id` tag, so a run resumed
after a restart does not log twice.
"""

import asyncio
import os
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, Self
from uuid import UUID

from mlflow.entities import Metric, RunTag
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from vendorgate.common.config import Settings
from vendorgate.common.cost import ModelPrice, total_cost_usd, usage_cost_usd
from vendorgate.common.logging import get_logger
from vendorgate.domain import DecisionOutcome, LLMUsage, RiskScore
from vendorgate.orchestrator.state import StepFailure

log = get_logger(__name__)

REQUEST_ID_TAG = "vendorgate.request_id"
DECISION_TAG = "vendorgate.decision"


class ReviewRunLog(Protocol):
    """Where the worker reports finished reviews and decisions."""

    async def review_paused(
        self,
        request_id: UUID,
        *,
        seconds: float,
        score: RiskScore | None,
        usage: Sequence[LLMUsage],
        failures: Sequence[StepFailure],
        dropped_findings: int,
        tags: Mapping[str, str],
    ) -> None:
        """Log a review that reached the approval pause or failed."""
        ...

    async def decision_recorded(self, request_id: UUID, outcome: DecisionOutcome) -> None:
        """Tag the review's run with the human decision."""
        ...


class MlflowReviewLog:
    """`ReviewRunLog` backed by an MLflow tracking server."""

    def __init__(
        self, client: MlflowClient, *, experiment: str, prices: Mapping[str, ModelPrice]
    ) -> None:
        self._client = client
        self._experiment = experiment
        self._prices = prices
        self._experiment_id: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Build from settings; nothing is contacted until the first log."""
        # The client reads its retry policy from the environment. Its defaults
        # retry for minutes, which would hold threads long after a review.
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "10")
        return cls(
            MlflowClient(tracking_uri=str(settings.mlflow_tracking_uri)),
            experiment=settings.mlflow_experiment,
            prices=settings.llm_prices,
        )

    async def review_paused(
        self,
        request_id: UUID,
        *,
        seconds: float,
        score: RiskScore | None,
        usage: Sequence[LLMUsage],
        failures: Sequence[StepFailure],
        dropped_findings: int,
        tags: Mapping[str, str],
    ) -> None:
        """Create the run for this review, unless one exists."""
        metrics = _metrics(seconds, usage, failures, dropped_findings, self._prices)
        run_tags = dict(tags) | {REQUEST_ID_TAG: str(request_id)}
        if score is not None:
            run_tags |= {
                "vendorgate.tier": str(score.tier),
                "vendorgate.recommendation": str(score.recommendation),
            }
        await self._best_effort(
            "review", request_id, self._create_run, request_id, run_tags, metrics
        )

    async def decision_recorded(self, request_id: UUID, outcome: DecisionOutcome) -> None:
        """Add the decision outcome to the review's run."""
        await self._best_effort("decision", request_id, self._tag_decision, request_id, outcome)

    async def _best_effort(
        self, what: str, request_id: UUID, fn: Callable[..., None], *args: object
    ) -> None:
        try:
            await asyncio.to_thread(fn, *args)
        except MlflowException as exc:
            log.warning(
                "mlflow_log_failed", what=what, request_id=str(request_id), error=str(exc)[:300]
            )

    def _create_run(
        self, request_id: UUID, tags: Mapping[str, str], metrics: Mapping[str, float]
    ) -> None:
        if self._find_run(request_id) is not None:
            return
        run = self._client.create_run(
            self._experiment_id_or_create(), run_name=f"review-{request_id}", tags=dict(tags)
        )
        now_ms = int(time.time() * 1_000)
        self._client.log_batch(
            run.info.run_id,
            metrics=[Metric(key, value, now_ms, 0) for key, value in metrics.items()],
        )
        self._client.set_terminated(run.info.run_id)

    def _tag_decision(self, request_id: UUID, outcome: DecisionOutcome) -> None:
        run_id = self._find_run(request_id)
        if run_id is None:
            log.warning("mlflow_run_missing", request_id=str(request_id))
            return
        self._client.log_batch(run_id, tags=[RunTag(DECISION_TAG, str(outcome))])

    def _find_run(self, request_id: UUID) -> str | None:
        runs = self._client.search_runs(
            [self._experiment_id_or_create()],
            filter_string=f"tags.`{REQUEST_ID_TAG}` = '{request_id}'",
            max_results=1,
        )
        return runs[0].info.run_id if runs else None

    def _experiment_id_or_create(self) -> str:
        if self._experiment_id is None:
            experiment = self._client.get_experiment_by_name(self._experiment)
            self._experiment_id = (
                experiment.experiment_id
                if experiment is not None
                else self._client.create_experiment(self._experiment)
            )
        return self._experiment_id


def _metrics(
    seconds: float,
    usage: Sequence[LLMUsage],
    failures: Sequence[StepFailure],
    dropped_findings: int,
    prices: Mapping[str, ModelPrice],
) -> dict[str, float]:
    """Run metrics: totals plus one set per step, e.g. `contract_review.output_tokens`."""
    metrics: dict[str, float] = {
        "duration_s": seconds,
        "llm_calls": sum(u.llm_calls for u in usage),
        "input_tokens": sum(u.input_tokens for u in usage),
        "output_tokens": sum(u.output_tokens for u in usage),
        "failed_steps": len(failures),
        "dropped_findings": dropped_findings,
    }
    total = total_cost_usd(usage, prices)
    if total is not None:
        metrics["cost_usd"] = total
    for step in usage:
        metrics |= {
            f"{step.step}.duration_s": step.duration_s,
            f"{step.step}.llm_calls": step.llm_calls,
            f"{step.step}.input_tokens": step.input_tokens,
            f"{step.step}.output_tokens": step.output_tokens,
        }
        cost = usage_cost_usd(step, prices)
        if cost is not None:
            metrics[f"{step.step}.cost_usd"] = cost
    return metrics
