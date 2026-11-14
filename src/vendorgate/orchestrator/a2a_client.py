"""`SpecialistClient` that calls the agents over A2A (ADR-0008, ADR-0014).

One JSON-RPC `SendMessage` per review: the `ReviewTask` goes as a data part,
the delegated token as the bearer header, and the review comes back as a
data artifact on the completed task. Transient failures (timeouts, network
errors, 5xx) are retried once; anything else fails the review at once.
"""

import asyncio
from collections.abc import Mapping

import httpx
from a2a.client import (
    A2AClientError,
    A2AClientTimeoutError,
    Client,
    ClientCallContext,
    ClientConfig,
    create_client,
)
from a2a.helpers import get_data_parts, get_message_text, new_data_message
from a2a.types import Role, SendMessageRequest, Task, TaskState

from vendorgate.common.logging import get_logger
from vendorgate.domain import ReviewKind, ReviewTask
from vendorgate.orchestrator.specialists import SpecialistError, SpecialistPayload

log = get_logger(__name__)


class A2ASpecialistClient:
    """Sends review tasks to the agents at `urls`; one A2A client per agent, made on first use."""

    def __init__(
        self,
        urls: Mapping[ReviewKind, str],
        http: httpx.AsyncClient,
        *,
        timeout_s: float,
        retries: int = 1,
        backoff_s: float = 0.5,
    ) -> None:
        self._urls = dict(urls)
        self._http = http
        self._timeout_s = timeout_s
        self._retries = retries
        self._backoff_s = backoff_s
        self._clients: dict[ReviewKind, Client] = {}

    async def review(self, kind: ReviewKind, task: ReviewTask, *, token: str) -> SpecialistPayload:
        """Return the agent's payload.

        Raises:
            SpecialistError: when the agent fails the task, answers with an
                unusable result, or stays unreachable after the retry.
        """
        request = SendMessageRequest(
            message=new_data_message(task.model_dump(mode="json"), role=Role.ROLE_USER)
        )
        context = ClientCallContext(
            timeout=self._timeout_s, service_parameters={"Authorization": f"Bearer {token}"}
        )
        for attempt in range(self._retries + 1):
            try:
                client = await self._client(kind)
                return await _send(client, request, context)
            except A2AClientError as exc:
                if attempt == self._retries or not _is_transient(exc):
                    raise SpecialistError(f"{kind} agent: {exc}") from exc
                log.warning("a2a_retry", agent=str(kind), error=str(exc)[:200])
                await asyncio.sleep(self._backoff_s)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _client(self, kind: ReviewKind) -> Client:
        if kind not in self._clients:
            config = ClientConfig(streaming=False, httpx_client=self._http)
            self._clients[kind] = await create_client(self._urls[kind], client_config=config)
        return self._clients[kind]


async def _send(
    client: Client, request: SendMessageRequest, context: ClientCallContext
) -> SpecialistPayload:
    task: Task | None = None
    async for response in client.send_message(request, context=context):
        if response.HasField("task"):
            task = response.task
    if task is None:
        raise SpecialistError("agent answered without a task")
    if task.status.state == TaskState.TASK_STATE_FAILED:
        reason = get_message_text(task.status.message) or "no reason given"
        raise SpecialistError(f"agent failed the review: {reason}")
    if task.status.state != TaskState.TASK_STATE_COMPLETED:
        raise SpecialistError(f"agent left the task {TaskState.Name(task.status.state)}")
    data = [part for artifact in task.artifacts for part in get_data_parts(artifact.parts)]
    if len(data) != 1 or not isinstance(data[0], Mapping):
        raise SpecialistError(f"expected one JSON result, got {len(data)} parts")
    return data[0]


def _is_transient(exc: A2AClientError) -> bool:
    """Timeouts, network errors and 5xx answers may succeed on a retry; 4xx will not."""
    if isinstance(exc, A2AClientTimeoutError):
        return True
    cause = exc.__cause__
    if isinstance(cause, httpx.HTTPStatusError):
        return cause.response.status_code >= 500
    return isinstance(cause, httpx.RequestError)
