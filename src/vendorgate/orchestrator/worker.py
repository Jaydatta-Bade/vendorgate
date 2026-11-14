"""Runs review threads in the background and keeps the `requests` row in step.

A review takes minutes, so the API admits a request and returns at once; the
worker drives the graph to its pause at `approval`, writing one audit event
per finished step (the progress stream reads those). Checkpoints are written
synchronously, so a run cut short by a restart continues from its last
finished step when `recover` runs at the next start-up.

Single-instance assumption: `recover` resumes every unfinished request, so
two replicas must not share a database until runs are leased (ADR-0012).
"""

import asyncio
from collections.abc import Coroutine
from typing import Any
from uuid import UUID

from vendorgate.common.logging import bind_request_id, get_logger
from vendorgate.domain import Caller, Decision, ReviewDocuments, VendorRequest
from vendorgate.guardrails import PiiRedactor
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import ReviewGraph
from vendorgate.orchestrator.runner import decision_command, review_input, thread_config
from vendorgate.orchestrator.state import GRAPH_VERSION
from vendorgate.store import ReviewStore

log = get_logger(__name__)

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
    ) -> None:
        self._graph = graph
        self._store = store
        self._context = context
        self._redactor = redactor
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
        await asyncio.shield(self._spawn(request_id, self._drive(request_id, command)))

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
        async with self._slots:
            try:
                graph_input = await review_input(caller, request, documents, self._redactor)
            except Exception as exc:
                await self._fail(request.request_id, exc)
                return
            await self._drive(request.request_id, graph_input)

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
            await self._drive(request_id, None)

    async def _drive(self, request_id: UUID, graph_input: Any) -> None:
        """Run the thread to its next pause or its end, recording progress."""
        config = thread_config(request_id)
        with bind_request_id(str(request_id)):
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
                elif snapshot.next:
                    raise RuntimeError(f"run stopped unexpectedly before {snapshot.next}")
            except asyncio.CancelledError:
                log.warning("review_cancelled")
                raise
            except Exception as exc:
                await self._fail(request_id, exc)

    async def _fail(self, request_id: UUID, exc: Exception) -> None:
        """Record a failed run.

        A background task has no caller to raise to, so the failure is
        stored and the request shows up as failed instead of hanging.
        """
        with bind_request_id(str(request_id)):
            log.error("review_failed", error_type=type(exc).__name__, exc_info=exc)
        reason = f"{type(exc).__name__}: {exc}"[:_REASON_LIMIT]
        await self._store.mark_failed(request_id, reason)
