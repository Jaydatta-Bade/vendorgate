import pytest

from vendorgate.auth import AccessDeniedError, can_read, check_can_decide, check_can_submit
from vendorgate.domain import Caller, Role

REQUESTER = "mira@halden.example"


def caller(sub: str, *roles: Role) -> Caller:
    return Caller(sub=sub, roles=frozenset(roles))


@pytest.mark.parametrize(
    ("who", "allowed"),
    [
        (caller(REQUESTER, Role.REQUESTER), True),
        (caller("lena@halden.example", Role.APPROVER), True),
        (caller("ada@halden.example", Role.ADMIN), True),
        (caller("omar@halden.example", Role.REQUESTER), False),
        (caller("nobody@halden.example"), False),
    ],
)
def test_who_can_read_a_request(who: Caller, allowed: bool) -> None:
    assert can_read(who, REQUESTER) is allowed


def test_approver_can_decide_on_someone_elses_request() -> None:
    check_can_decide(caller("lena@halden.example", Role.APPROVER), REQUESTER)


@pytest.mark.parametrize(
    ("who", "reason"),
    [
        (caller(REQUESTER, Role.REQUESTER, Role.APPROVER), "your own request"),
        (caller("ada@halden.example", Role.ADMIN), "approver role"),
        (caller("omar@halden.example", Role.REQUESTER), "approver role"),
    ],
)
def test_who_cannot_decide(who: Caller, reason: str) -> None:
    with pytest.raises(AccessDeniedError, match=reason):
        check_can_decide(who, REQUESTER)


def test_submitting_needs_the_requester_role() -> None:
    check_can_submit(caller(REQUESTER, Role.REQUESTER))
    with pytest.raises(AccessDeniedError, match="requester role"):
        check_can_submit(caller("lena@halden.example", Role.APPROVER))
