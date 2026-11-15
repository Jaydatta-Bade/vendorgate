"""Runs review threads in the background and keeps the `requests` row in step.

A review takes minutes, so the API admits a request and returns at once; the
worker drives the graph to its pause at `approval`, writing one audit event
per finished step (the progress stream reads those). Checkpoints are written
synchronously, so a run cut short by a restart continues from its last
finished step when `recover` runs at the next start-up.

Single-instance assumption: `recover` resumes every unfinished request, so
two replicas must not share a database until runs are leased (ADR-0012).

Each run is one `review` span. When a run pauses for approval or fails, its
metrics are recorded and, if configured, its MLflow run is logged in the
background (ADR-0016).
"""

import asyncio
import time
from collections.abc import Coroutine, Mapping
from typing import Any
from uuid import UUID

from opentelemetry import trace
from opentelemetry.trace import StatusCode

from vendorgate.common.cost import ModelPrice
from vendorgate.common.logging import bind_request_id, get_logger
from vendorgate.common.telemetry import REQUEST_ID, USER_ID
from vendorgate.domain import Caller, Decision, ReviewDocuments, VendorRequest
from vendorgate.guardrails import PiiRedactor
from vendorgate.orchestrator import metrics
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.mlflow_log import ReviewRunLog
from vendorgate.orchestrator.runner import decision_command, review_input, thread_config
from vendorgate.orchestrator.state import GRAPH_VERSION
from vendorgate.store import ReviewStore

log = get_logger(__name__)
_tracer = trace.get_tracer(__name__)

_INTERRUPT_KEY = "__interrupt__"
_REASON_LIMIT = 500


class DecisionConflictError(Exception):
    """The request is not awaiting a decision, or another decision claimed it first."""


class ReviewWorker:
    """Starts, resumes and recovers review runs as tracked asyncio tasks."""

    def __init__(
        self,
        graph: ReviewGraph,
        store: ReviewStore,
        context: ReviewContext,
        redactor: PiiRedactor,
        *,
        max_concurrent_reviews: int,
        prices: Mapping[str, ModelPrice],
        run_log: ReviewRunLog | None = None,
    ) -> None:
        self._graph = graph
        self._store = store
        self._context = context
        self._redactor = redactor
        self._prices = prices
        self._run_log = run_log
        self._slots = asyncio.Semaphore(max_concurrent_reviews)
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, caller: Caller, request: VendorRequest, documents: ReviewDocuments) -> None:
        """Begin reviewing an admitted request; returns without waiting."""
        self._spawn(request.request_id, self._review(caller, request, documents))

    async def decide(self, decision: Decision) -> None:
        """Apply a human decision and wait until it is recorded.

        The claim makes concurrent decisions safe: only one caller moves the
        request to `deciding`. The run is shielded so a client disconnect
        does not cancel a decision halfway.

        Raises:
            DecisionConflictError: the request is not awaiting a decision.
            DecisionNotExpectedError, IncompatibleGraphVersionError: from
                `runner.decision_command`; the claim is released first.
        """
        request_id = decision.request_id
        if not await self._store.claim_for_decision(request_id):
            raise DecisionConflictError(f"request {request_id} is not awaiting a decision")
        try:
            command = await decision_command(self._graph, decision)
        except Exception:
            await self._store.release_claim(request_id)
            raise
        await asyncio.shield(
            self._spawn(request_id, self._drive(request_id, command, user=decision.approver))
        )
        if self._run_log is not None:
            self._spawn(request_id, self._run_log.decision_recorded(request_id, decision.outcome))

    async def recover(self) -> int:
        """Resume runs interrupted by a stop or crash; return how many were found."""
        unfinished = await self._store.list_unfinished()
        for record in unfinished:
            self._spawn(record.request_id, self._resume(record.request_id))
        if unfinished:
            log.info("reviews_recovered", count=len(unfinished))
        return len(unfinished)

    async def aclose(self, grace_s: float) -> None:
        """Wait up to `grace_s` for running reviews, then cancel the rest.

        Cancelled runs keep status `running` and their last checkpoint, so
        the next start-up recovers them.
        """
        if not self._tasks:
            return
        _, pending = await asyncio.wait(set(self._tasks), timeout=grace_s)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if pending:
            log.warning("reviews_interrupted_by_shutdown", count=len(pending))

    def _spawn(self, request_id: UUID, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work, name=f"review-{request_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _review(
        self, caller: Caller, request: VendorRequest, documents: ReviewDocuments
    ) -> None:
        started = time.monotonic()
        async with self._slots:
            try:
                graph_input = await review_input(caller, request, documents, self._redactor)
            except Exception as exc:
                await self._fail(request.request_id, exc)
                return
            await self._drive(request.request_id, graph_input, user=caller.sub, started=started)

    async def _resume(self, request_id: UUID) -> None:
        snapshot = await self._graph.aget_state(thread_config(request_id))
        if not snapshot.values:
            # Stopped before the first checkpoint: the submission was never
            # stored outside the graph, so it cannot be replayed.
            await self._store.mark_failed(
                request_id, "interrupted before the review was saved; please resubmit"
            )
            return
        version = snapshot.values.get("graph_version")
        if version != GRAPH_VERSION and snapshot.next != ("approval",):
            # Older runs can only be finished from the approval pause
            # (ADR-0011); mid-review they lack state the current nodes need.
            await self._store.mark_failed(
                request_id, f"started under graph version {version!r}; please resubmit"
            )
            return
        async with self._slots:
            await self._drive(request_id, None, user=None, started=time.monotonic())

    async def _drive(
        self,
        request_id: UUID,
        graph_input: Any,
        *,
        user: str | None,
        started: float | None = None,
    ) -> None:
        """Run the thread to its next pause or its end, recording progress.

        `started` is set for runs that review (not for a decision's resume);
        those runs report their metrics when they pause or fail.
        """
        config = thread_config(request_id)
        attributes = {REQUEST_ID: str(request_id)} | ({USER_ID: user} if user else {})
        with (
            bind_request_id(str(request_id)),
            _tracer.start_as_current_span("review", attributes=attributes) as span,
        ):
            try:
                async for chunk in self._graph.astream(
                    graph_input,
                    config=config,
                    context=self._context,
                    stream_mode="updates",
                    durability="sync",
                ):
                    for step in chunk:
                        if step != _INTERRUPT_KEY:
                            await self._store.record_step(request_id, step)
                snapshot = await self._graph.aget_state(config)
                if snapshot.next == ("approval",):
                    await self._store.mark_awaiting_decision(request_id, snapshot.values["score"])
                    if started is not None:
                        self._report(request_id, snapshot.values, started, "awaiting_decision")
                elif snapshot.next:
                    raise RuntimeError(f"run stopped unexpectedly before {snapshot.next}")
            except asyncio.CancelledError:
                log.warning("review_cancelled")
                raise
            except Exception as exc:
                span.set_status(StatusCode.ERROR, f"{type(exc).__name__}: {exc}"[:200])
                await self._fail(request_id, exc)
                if started is not None:
                    values = (await self._graph.aget_state(config)).values
                    self._report(request_id, values, started, "failed")

    def _report(
        self, request_id: UUID, values: Mapping[str, Any], started: float, outcome: str
    ) -> None:
        """Record a finished review's metrics and log its MLflow run in the background."""
        seconds = time.monotonic() - started
        usage = values.get("usage", [])
        failures = values.get("failures", [])
        dropped = values.get("dropped_findings", 0)
        metrics.record_review(
            seconds=seconds,
            outcome=outcome,
            usage=usage,
            failures=failures,
            dropped_findings=dropped,
            prices=self._prices,
        )
        if self._run_log is None:
            return
        tags = {f"vendorgate.{key}": value for key, value in self._context.versions.items()}
        tags["vendorgate.graph_version"] = str(values.get("graph_version", "unknown"))
        tags["vendorgate.outcome"] = outcome
        self._spawn(
            request_id,
            self._run_log.review_paused(
                request_id,
                seconds=seconds,
                score=values.get("score"),
                usage=usage,
                failures=failures,
                dropped_findings=dropped,
                tags=tags,
            ),
        )

    async def _fail(self, request_id: UUID, exc: Exception) -> None:
        """Record a failed run.

        A background task has no caller to raise to, so the failure is
        stored and the request shows up as failed instead of hanging.
        """
        with bind_request_id(str(request_id)):
            log.error("review_failed", error_type=type(exc).__name__, exc_info=exc)
        reason = f"{type(exc).__name__}: {exc}"[:_REASON_LIMIT]
        await self._store.mark_failed(request_id, reason)
