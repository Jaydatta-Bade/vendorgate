"""Base class and shared helpers for domain models."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict


class DomainModel(BaseModel):
    """Immutable model that rejects unknown fields.

    Agent output is untrusted (ADR-0007), so an unexpected field is an error
    rather than something silently dropped.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)
