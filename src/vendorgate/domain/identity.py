"""Who is calling: the authenticated person behind a request or decision."""

from pydantic import Field

from vendorgate.domain.base import DomainModel
from vendorgate.domain.enums import Role


class Caller(DomainModel):
    """An authenticated person, from a verified token (ADR-0004).

    Stored in graph state so a review resumed after a restart still knows
    on whose behalf it runs.
    """

    sub: str = Field(min_length=1, max_length=200)
    roles: frozenset[Role] = frozenset()

    def has(self, role: Role) -> bool:
        """Whether the caller holds `role`."""
        return role in self.roles
