"""Runs one review workflow as an A2A task.

The request carries a `ReviewTask` as a data part; the result goes back as a
data artifact, with a `usage` block beside the workflow's own keys so the
orchestrator can account for cost. Expected failures (bad input, LLM
errors, budget, deadline) end the task as failed with a reason the
orchestrator records.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping

from a2a.helpers import get_data_parts, new_data_part, new_task_from_user_message, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import TaskState
from opentelemetry import trace
from pydantic import ValidationError

from vendorgate.agents.common.budget import AgentBudget, BudgetExceededError
from vendorgate.agents.common.mcp import ToolCallError
from vendorgate.common.logging import get_logger
from vendorgate.common.telemetry import USER_ID
from vendorgate.domain import Caller, ReviewTask
from vendorgate.llm import LLMCallError

log = get_logger(__name__)
_tracer = trace.get_tracer(__name__)

type ReviewWorkflow = Callable[[ReviewTask, AgentBudget, Caller], Awaitable[Mapping[str, object]]]

# Where the auth middleware leaves the verified caller for the executor.
CALLER_STATE_KEY = "vendorgate.caller"

RESULT_ARTIFACT = "review"
USAGE_KEY = "usage"


class ReviewFailedError(Exception):
    """The workflow could not produce a review; the message says why."""


class ReviewExecutor(AgentExecutor):
    """Turns an A2A message into one call of `workflow`, under a budget and deadline."""

    def __init__(
        self,
        workflow: ReviewWorkflow,
        *,
        model: str,
        budget: Callable[[], AgentBudget],
        deadline_s: float,
    ) -> None:
        self._workflow = workflow
        self._model = model
        self._budget = budget
        self._deadline_s = deadline_s

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Validate the task, run the workflow, and publish the result or the failure."""
        if context.message is None:
            raise ReviewFailedError("request has no message")
        task = context.current_task or new_task_from_user_message(context.message)
        if context.current_task is None:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.update_status(TaskState.TASK_STATE_WORKING)
        budget = self._budget()
        reason: str | None = None
        with _tracer.start_as_current_span("review") as span:
            try:
                review_task = _review_task(context)
                caller = _caller(context)
                span.set_attribute(USER_ID, caller.sub)
                async with asyncio.timeout(self._deadline_s):
                    result = await self._workflow(review_task, budget, caller)
            except TimeoutError:
                reason = f"review did not finish within {self._deadline_s:g}s"
            except (ReviewFailedError, LLMCallError, BudgetExceededError, ToolCallError) as exc:
                reason = f"{type(exc).__name__}: {exc}"
            span.set_attributes(
                {
                    "vendorgate.llm_calls": budget.llm_calls,
                    "vendorgate.output_tokens": budget.output_tokens,
                }
            )
            if reason is not None:
                span.set_status(trace.StatusCode.ERROR, reason[:200])
                await _fail(updater, reason)
                return
        usage = {
            "model": self._model,
            "llm_calls": budget.llm_calls,
            "input_tokens": budget.input_tokens,
            "output_tokens": budget.output_tokens,
        }
        payload = dict(result) | {USAGE_KEY: usage}
        await updater.add_artifact([new_data_part(payload)], name=RESULT_ARTIFACT)
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Reviews are short and not cancellable."""
        raise NotImplementedError("review tasks cannot be cancelled")


def _caller(context: RequestContext) -> Caller:
    caller = context.call_context.state.get(CALLER_STATE_KEY)
    if not isinstance(caller, Caller):
        raise ReviewFailedError("no verified caller on the request")
    return caller


def _review_task(context: RequestContext) -> ReviewTask:
    assert context.message is not None  # noqa: S101 - checked by execute
    parts = get_data_parts(context.message.parts)
    if len(parts) != 1:
        raise ReviewFailedError(f"expected one data part with the review task, got {len(parts)}")
    try:
        return ReviewTask.model_validate(parts[0])
    except ValidationError as exc:
        raise ReviewFailedError(f"invalid review task: {exc.error_count()} errors") from exc


async def _fail(updater: TaskUpdater, reason: str) -> None:
    log.warning("review_failed", reason=reason)
    await updater.failed(new_text_message(reason[:500]))
