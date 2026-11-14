"""Requests, decisions and the append-only audit log.

`requests` is the admission record: a row exists before the graph starts, so
a request lost before its first checkpoint is still visible. No table here
holds contract or security-summary text; that lives only in checkpoints,
which the retention job deletes.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the tables and the trigger that keeps `audit_events` append-only."""
    op.execute(
        """
        CREATE TABLE requests (
            request_id          uuid PRIMARY KEY,
            requester           text NOT NULL,
            vendor_name         text NOT NULL,
            product_name        text NOT NULL,
            status              text NOT NULL CHECK (status IN
                                    ('running', 'awaiting_decision', 'deciding',
                                     'decided', 'failed')),
            idempotency_key     text UNIQUE,
            submission_hash     text NOT NULL,
            graph_version       text NOT NULL,
            created_at          timestamptz NOT NULL DEFAULT now(),
            updated_at          timestamptz NOT NULL DEFAULT now(),
            finished_at         timestamptz,
            documents_purged_at timestamptz
        )
        """
    )
    op.execute("CREATE INDEX requests_status_idx ON requests (status)")
    op.execute(
        """
        CREATE TABLE decisions (
            request_id    uuid PRIMARY KEY REFERENCES requests (request_id),
            outcome       text NOT NULL CHECK (outcome IN ('approved', 'rejected')),
            approver      text NOT NULL,
            comment       text,
            decided_at    timestamptz NOT NULL,
            score         jsonb NOT NULL,
            versions      jsonb NOT NULL,
            recorded_at   timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE audit_events (
            event_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id  uuid NOT NULL REFERENCES requests (request_id),
            event_type  text NOT NULL,
            actor       text NOT NULL,
            payload     jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX audit_events_request_idx ON audit_events (request_id, event_id)")
    op.execute(
        """
        CREATE FUNCTION audit_events_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only (% refused)', TG_OP;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_no_update_delete
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()
        """
    )


def downgrade() -> None:
    """Drop everything `upgrade` created."""
    op.execute("DROP TABLE audit_events")
    op.execute("DROP FUNCTION audit_events_append_only()")
    op.execute("DROP TABLE decisions")
    op.execute("DROP TABLE requests")
