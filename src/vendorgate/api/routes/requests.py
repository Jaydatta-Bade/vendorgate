"""Submitting requests, following their progress, and deciding on them."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from fastapi.sse import EventSourceResponse, ServerSentEvent

from vendorgate.api.dependencies import (
    CallerDep,
    ServicesDep,
    enforce_rate_limit,
    readable_request,
)
from vendorgate.api.problems import ProblemError
from vendorgate.api.schemas import (
    AcceptedOut,
    DecisionIn,
    Links,
    RequestOut,
    SubmissionIn,
)
from vendorgate.api.services import Services
from vendorgate.auth import AccessDeniedError, check_can_decide, check_can_submit
from vendorgate.domain import Caller, ReviewDocuments, VendorRequest, VendorRequestDraft
from vendorgate.ingest import DocumentError, document_text
from vendorgate.orchestrator.runner import (
    DecisionNotExpectedError,
    IncompatibleGraphVersionError,
    thread_config,
)
from vendorgate.orchestrator.state import GRAPH_VERSION
from vendorgate.orchestrator.worker import DecisionConflictError
from vendorgate.store import IdempotencyConflictError, RequestRecord, RequestStatus

router = APIRouter(prefix="/v1/requests", tags=["requests"])

RecordDep = Annotated[RequestRecord, Depends(readable_request)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)]

_FINISHED = frozenset({RequestStatus.DECIDED, RequestStatus.FAILED})
_URL_FIELD = Form(description="https URL of a PDF or plain-text document, instead of a file.")


@router.post("", status_code=202, response_model=AcceptedOut)
async def submit(
    submission: SubmissionIn,
    response: Response,
    caller: CallerDep,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> AcceptedOut:
    """Admit a request with its documents as text and start the review.

    The requester is the authenticated caller.
    """
    _check_submit(services, caller)
    return await _admit(services, caller, submission, idempotency_key, response)


@router.post("/upload", status_code=202, response_model=AcceptedOut)
async def submit_upload(
    request: Annotated[str, Form(description="The request as JSON (VendorRequestDraft).")],
    response: Response,
    caller: CallerDep,
    services: ServicesDep,
    contract: Annotated[UploadFile | None, File(description="PDF or UTF-8 text.")] = None,
    contract_url: Annotated[str | None, _URL_FIELD] = None,
    security_summary: Annotated[UploadFile | None, File(description="PDF or UTF-8 text.")] = None,
    security_summary_url: Annotated[str | None, _URL_FIELD] = None,
    idempotency_key: IdempotencyKey = None,
) -> AcceptedOut:
    """Admit a request whose documents are uploaded as files or given as https URLs.

    Each document comes as exactly one of a file or a URL. URLs are fetched
    under the SSRF rules of ADR-0019 before the request is admitted.
    """
    _check_submit(services, caller)
    try:
        documents = ReviewDocuments(
            contract_text=await _document(services, "contract", contract, contract_url),
            security_summary=await _document(
                services, "security_summary", security_summary, security_summary_url
            ),
        )
    except DocumentError as exc:
        raise ProblemError(422, str(exc), title="Unusable document") from exc
    submission = SubmissionIn(
        request=VendorRequestDraft.model_validate_json(request), documents=documents
    )
    return await _admit(services, caller, submission, idempotency_key, response)


@router.get("/{request_id}", response_model=RequestOut)
async def get_request(record: RecordDep, services: ServicesDep) -> RequestOut:
    """Current status, score, findings and decision of a request."""
    return await _view(services, record)


@router.get("/{request_id}/events", response_class=EventSourceResponse)
async def stream_events(
    record: RecordDep,
    services: ServicesDep,
    last_event_id: Annotated[int | None, Header(alias="Last-Event-ID", ge=0)] = None,
) -> AsyncIterator[ServerSentEvent]:
    """Stream the request's audit events as Server-Sent Events.

    Starts after `Last-Event-ID` when a client reconnects, and ends once the
    request is decided or failed, or after the configured maximum duration.
    """
    settings, store = services.settings, services.store
    cursor = last_event_id or 0
    deadline = asyncio.get_running_loop().time() + settings.events_max_duration_s
    while True:
        # Read the status before the events: a finishing status change and
        # its audit event commit together, so the final event is never missed.
        current = await store.get(record.request_id)
        finished = current is not None and current.status in _FINISHED
        batch = await store.events_after(record.request_id, cursor)
        for event in batch:
            cursor = event.event_id
            yield ServerSentEvent(
                id=str(event.event_id),
                event=event.event_type,
                data={
                    "actor": event.actor,
                    "payload": event.payload,
                    "created_at": event.created_at.isoformat(),
                },
            )
        if batch:
            continue
        if finished or asyncio.get_running_loop().time() >= deadline:
            return
        await asyncio.sleep(settings.events_poll_interval_s)


@router.post("/{request_id}/decision", response_model=RequestOut)
async def decide(
    record: RecordDep, body: DecisionIn, caller: CallerDep, services: ServicesDep
) -> RequestOut:
    """Approve or reject a request that is awaiting a decision.

    Needs the approver role, and the approver cannot be the requester. The
    approver recorded is the caller. Concurrent decisions on one request:
    one succeeds, the others get 409.
    """
    try:
        check_can_decide(caller, record.requester)
    except AccessDeniedError as exc:
        raise ProblemError(403, str(exc)) from exc
    enforce_rate_limit(services.decision_limit, caller)
    decision = body.to_decision(record.request_id, approver=caller.sub)
    try:
        await services.worker.decide(decision)
    except (DecisionConflictError, DecisionNotExpectedError) as exc:
        raise ProblemError(409, str(exc), title="Not awaiting a decision") from exc
    except IncompatibleGraphVersionError as exc:
        raise ProblemError(409, str(exc), title="Review must be restarted") from exc
    updated = await services.store.get(record.request_id)
    if updated is None or updated.status is not RequestStatus.DECIDED:
        raise ProblemError(500, f"decision on request {record.request_id} was not recorded")
    return await _view(services, updated)


def _check_submit(services: Services, caller: Caller) -> None:
    """Role and rate limit, checked before the body is processed further."""
    try:
        check_can_submit(caller)
    except AccessDeniedError as exc:
        raise ProblemError(403, str(exc)) from exc
    enforce_rate_limit(services.submission_limit, caller)


async def _admit(
    services: Services,
    caller: Caller,
    submission: SubmissionIn,
    idempotency_key: str | None,
    response: Response,
) -> AcceptedOut:
    request = VendorRequest.model_validate(
        submission.request.model_dump() | {"requester": caller.sub}
    )
    try:
        admission = await services.store.admit(
            request,
            idempotency_key=idempotency_key,
            submission_hash=submission.fingerprint(),
            graph_version=GRAPH_VERSION,
        )
    except IdempotencyConflictError as exc:
        raise ProblemError(422, str(exc), title="Idempotency key reused") from exc
    if admission.created:
        services.worker.start(caller, request, submission.documents)
    record = admission.record
    links = _links(record.request_id)
    response.headers["Location"] = links.self
    return AcceptedOut(request_id=record.request_id, status=record.status, links=links)


async def _view(services: Services, record: RequestRecord) -> RequestOut:
    values: dict[str, Any] = {}
    if record.documents_purged_at is None:
        snapshot = await services.graph.aget_state(thread_config(record.request_id))
        values = snapshot.values
    recorded = await services.store.get_decision(record.request_id)
    return RequestOut(
        request_id=record.request_id,
        status=record.status,
        requester=record.requester,
        vendor_name=record.vendor_name,
        product_name=record.product_name,
        graph_version=record.graph_version,
        created_at=record.created_at,
        updated_at=record.updated_at,
        finished_at=record.finished_at,
        documents_purged=record.documents_purged_at is not None,
        score=recorded.score if recorded else values.get("score"),
        findings=values.get("findings", []),
        failures=values.get("failures", []),
        decision=recorded.decision if recorded else None,
        links=_links(record.request_id),
    )


def _links(request_id: UUID) -> Links:
    base = f"{router.prefix}/{request_id}"
    return Links(self=base, events=f"{base}/events")


async def _document(
    services: Services, field: str, upload: UploadFile | None, url: str | None
) -> str:
    """Text of one document, from its uploaded file or its URL."""
    if upload is not None and url is None:
        data, name = await upload.read(), upload.filename or field
    elif url is not None and upload is None:
        data, name = await services.fetcher.fetch(url), field
    else:
        raise ProblemError(
            422,
            f"Send {field} as a file or as {field}_url, not both or neither.",
            title="Bad document",
        )
    return await document_text(data, max_pages=services.settings.max_pdf_pages, name=name)
