"""Who may do what with a request. Plain functions so the rules test without HTTP."""

from vendorgate.domain import Caller, Role


class AccessDeniedError(Exception):
    """The caller is authenticated but not allowed to do this."""


def check_can_submit(caller: Caller) -> None:
    """Submitting needs the requester role."""
    if not caller.has(Role.REQUESTER):
        raise AccessDeniedError("submitting a request needs the requester role")


def can_read(caller: Caller, requester: str) -> bool:
    """The requester, approvers and admins may read a request and its events."""
    return caller.sub == requester or caller.has(Role.APPROVER) or caller.has(Role.ADMIN)


def check_can_decide(caller: Caller, requester: str) -> None:
    """Deciding needs the approver role, and nobody decides on their own request."""
    if not caller.has(Role.APPROVER):
        raise AccessDeniedError("deciding needs the approver role")
    if caller.sub == requester:
        raise AccessDeniedError("you cannot decide on your own request")
