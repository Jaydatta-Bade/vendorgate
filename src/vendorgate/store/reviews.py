"""Request lifecycle, decisions and audit events in Postgres.

Every status change is a conditional UPDATE, so two callers racing on the
same request cannot both win. Each change writes its audit row in the same
transaction. Nothing here stores document text.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from vendorgate.domain import Decision, RiskScore, VendorRequest
from vendorgate.store.pool import Pool
from vendorgate.store.records import (
    Admission,
    AuditEvent,
    IdempotencyConflictError,
    RecordedDecision,
    RequestRecord,
    RequestStatus,
)

SYSTEM_ACTOR = "system"

_REQUEST_COLUMNS = """
    request_id, requester, vendor_name, product_name, status, graph_version,
    created_at, updated_at, finished_at, documents_purged_at
"""
_UNFINISHED = (RequestStatus.RUNNING, RequestStatus.DECIDING)
_FINISHED = (RequestStatus.DECIDED, RequestStatus.FAILED)


class ReviewStore:
    """Reads and writes the `requests`, `decisions` and `audit_events` tables."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def admit(
        self,
        request: VendorRequest,
        *,
        idempotency_key: str | None,
        submission_hash: str,
        graph_version: str,
    ) -> Admission:
        """Record a new request as running, or return the one already admitted under the key.

        Keys are scoped to the requester, so two callers never share one.

        Raises:
            IdempotencyConflictError: the key was used for a different submission.
        """
        async with self._pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                f"""
                INSERT INTO requests (request_id, requester, vendor_name, product_name,
                                      status, idempotency_key, submission_hash, graph_version)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (requester, idempotency_key) DO NOTHING
                RETURNING {_REQUEST_COLUMNS}
                """,  # noqa: S608 - column list is a constant
                (
                    request.request_id,
                    request.requester,
                    request.vendor_name,
                    request.product_name,
                    RequestStatus.RUNNING,
                    idempotency_key,
                    submission_hash,
                    graph_version,
                ),
            )
            row = await cur.fetchone()
            if row is not None:
                await _append_event(
                    conn, request.request_id, "request_received", request.requester, {}
                )
                return Admission(record=_record(row), created=True)

            cur = await conn.execute(
                f"SELECT {_REQUEST_COLUMNS}, submission_hash FROM requests "  # noqa: S608
                "WHERE requester = %s AND idempotency_key = %s",
                (request.requester, idempotency_key),
            )
            existing = await cur.fetchone()
        if existing is None:  # pragma: no cover - the conflicting row cannot vanish
            raise RuntimeError(f"idempotency key {idempotency_key!r} conflicted but is missing")
        if existing["submission_hash"] != submission_hash:
            raise IdempotencyConflictError(
                f"idempotency key {idempotency_key!r} was used for a different submission"
            )
        return Admission(record=_record(existing), created=False)

    async def get(self, request_id: UUID) -> RequestRecord | None:
        """Return the request, or None if it was never admitted."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM requests WHERE request_id = %s",  # noqa: S608
                (request_id,),
            )
            row = await cur.fetchone()
        return None if row is None else _record(row)

    async def get_decision(self, request_id: UUID) -> RecordedDecision | None:
        """Return the recorded decision, or None if there is none yet."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT request_id, outcome, approver, comment, decided_at, score, versions
                FROM decisions WHERE request_id = %s
                """,
                (request_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        decision = Decision(
            request_id=row["request_id"],
            outcome=row["outcome"],
            approver=row["approver"],
            comment=row["comment"],
            decided_at=row["decided_at"],
        )
        return RecordedDecision(
            decision=decision,
            score=RiskScore.model_validate(row["score"]),
            versions=row["versions"],
        )

    async def record_step(self, request_id: UUID, step: str) -> None:
        """Log that a graph step finished (drives the progress stream)."""
        async with self._pool.connection() as conn:
            await _append_event(conn, request_id, "step_completed", SYSTEM_ACTOR, {"step": step})

    async def mark_awaiting_decision(self, request_id: UUID, score: RiskScore) -> None:
        """Move a running request to `awaiting_decision` once the graph pauses."""
        await self._transition(
            request_id,
            to=RequestStatus.AWAITING_DECISION,
            allowed_from=(RequestStatus.RUNNING, RequestStatus.DECIDING),
            event_type="awaiting_decision",
            payload={
                "tier": str(score.tier),
                "recommendation": str(score.recommendation),
            },
        )

    async def mark_failed(self, request_id: UUID, reason: str) -> None:
        """Record that the run stopped with an error; a human sees the reason."""
        await self._transition(
            request_id,
            to=RequestStatus.FAILED,
            allowed_from=(RequestStatus.RUNNING, RequestStatus.DECIDING),
            event_type="run_failed",
            payload={"reason": reason},
            finished=True,
        )

    async def claim_for_decision(self, request_id: UUID) -> bool:
        """Atomically take the request from `awaiting_decision` to `deciding`.

        Returns False when the request is in any other state, including when a
        concurrent caller claimed it first.
        """
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE requests SET status = %s, updated_at = now()
                WHERE request_id = %s AND status = %s
                RETURNING request_id
                """,
                (RequestStatus.DECIDING, request_id, RequestStatus.AWAITING_DECISION),
            )
            return await cur.fetchone() is not None

    async def release_claim(self, request_id: UUID) -> None:
        """Hand a claimed request back so another decision can be submitted."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                UPDATE requests SET status = %s, updated_at = now()
                WHERE request_id = %s AND status = %s
                """,
                (RequestStatus.AWAITING_DECISION, request_id, RequestStatus.DECIDING),
            )

    async def record_decision(
        self, decision: Decision, score: RiskScore, versions: Mapping[str, str]
    ) -> None:
        """Write the decision, its audit row and the final status in one transaction.

        Safe to call twice for the same request: a replayed `act` step finds
        the decision already there and changes nothing.
        """
        async with self._pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                """
                INSERT INTO decisions (request_id, outcome, approver, comment, decided_at,
                                       score, versions)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (request_id) DO NOTHING
                RETURNING request_id
                """,
                (
                    decision.request_id,
                    decision.outcome,
                    decision.approver,
                    decision.comment,
                    decision.decided_at,
                    Jsonb(score.model_dump(mode="json")),
                    Jsonb(dict(versions)),
                ),
            )
            if await cur.fetchone() is None:
                return
            await _append_event(
                conn,
                decision.request_id,
                "decision_recorded",
                decision.approver,
                {"outcome": str(decision.outcome), "comment": decision.comment},
            )
            await conn.execute(
                """
                UPDATE requests SET status = %s, updated_at = now(), finished_at = now()
                WHERE request_id = %s
                """,
                (RequestStatus.DECIDED, decision.request_id),
            )

    async def list_unfinished(self) -> list[RequestRecord]:
        """Requests whose run was interrupted (process stopped mid-run or mid-decision)."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                f"SELECT {_REQUEST_COLUMNS} FROM requests WHERE status = ANY(%s) "  # noqa: S608
                "ORDER BY created_at",
                ([str(s) for s in _UNFINISHED],),
            )
            rows = await cur.fetchall()
        return [_record(row) for row in rows]

    async def list_purgeable(self, finished_before: datetime) -> list[UUID]:
        """Finished requests past retention whose documents are still stored."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT request_id FROM requests
                WHERE status = ANY(%s) AND finished_at < %s AND documents_purged_at IS NULL
                ORDER BY finished_at
                """,
                ([str(s) for s in _FINISHED], finished_before),
            )
            rows = await cur.fetchall()
        return [row["request_id"] for row in rows]

    async def mark_purged(self, request_id: UUID) -> None:
        """Note that the request's documents were deleted."""
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE requests SET documents_purged_at = now() WHERE request_id = %s",
                (request_id,),
            )
            await _append_event(conn, request_id, "documents_purged", SYSTEM_ACTOR, {})

    async def events_after(
        self, request_id: UUID, after_event_id: int, limit: int = 100
    ) -> list[AuditEvent]:
        """Audit events of one request with an id above `after_event_id`, oldest first."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT event_id, request_id, event_type, actor, payload, created_at
                FROM audit_events
                WHERE request_id = %s AND event_id > %s
                ORDER BY event_id
                LIMIT %s
                """,
                (request_id, after_event_id, limit),
            )
            rows = await cur.fetchall()
        return [AuditEvent(**row) for row in rows]

    async def _transition(
        self,
        request_id: UUID,
        *,
        to: RequestStatus,
        allowed_from: tuple[RequestStatus, ...],
        event_type: str,
        payload: dict[str, Any],
        finished: bool = False,
    ) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                """
                UPDATE requests
                SET status = %s, updated_at = now(),
                    finished_at = CASE WHEN %s THEN now() ELSE finished_at END
                WHERE request_id = %s AND status = ANY(%s)
                RETURNING request_id
                """,
                (to, finished, request_id, [str(s) for s in allowed_from]),
            )
            if await cur.fetchone() is not None:
                await _append_event(conn, request_id, event_type, SYSTEM_ACTOR, payload)


async def _append_event(
    conn: AsyncConnection[DictRow],
    request_id: UUID,
    event_type: str,
    actor: str,
    payload: dict[str, Any],
) -> None:
    await conn.execute(
        """
        INSERT INTO audit_events (request_id, event_type, actor, payload)
        VALUES (%s, %s, %s, %s)
        """,
        (request_id, event_type, actor, Jsonb(payload)),
    )


def _record(row: DictRow) -> RequestRecord:
    return RequestRecord(
        request_id=row["request_id"],
        requester=row["requester"],
        vendor_name=row["vendor_name"],
        product_name=row["product_name"],
        status=RequestStatus(row["status"]),
        graph_version=row["graph_version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
        documents_purged_at=row["documents_purged_at"],
    )
