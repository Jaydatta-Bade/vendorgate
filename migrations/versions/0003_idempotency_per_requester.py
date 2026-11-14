"""Scope idempotency keys to the requester.

With callers authenticated (Phase 4), a key is only meaningful per caller:
a global key would let one user's retry return another user's request.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Replace the global unique key with one per requester."""
    op.execute("ALTER TABLE requests DROP CONSTRAINT requests_idempotency_key_key")
    op.execute(
        "ALTER TABLE requests ADD CONSTRAINT requests_requester_idempotency_key_key "
        "UNIQUE (requester, idempotency_key)"
    )


def downgrade() -> None:
    """Restore the global unique key (fails if two requesters share a key)."""
    op.execute("ALTER TABLE requests DROP CONSTRAINT requests_requester_idempotency_key_key")
    op.execute(
        "ALTER TABLE requests ADD CONSTRAINT requests_idempotency_key_key UNIQUE (idempotency_key)"
    )
