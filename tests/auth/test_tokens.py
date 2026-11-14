import base64
import hashlib
import hmac
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest

from vendorgate.auth import InvalidTokenError, ServiceTokenIssuer, TokenVerifier, agent_audience
from vendorgate.auth.devkeys import (
    ISSUER_PRIVATE_KEY,
    ISSUER_PUBLIC_KEY,
    SERVICE_PRIVATE_KEY,
    SERVICE_PUBLIC_KEY,
)
from vendorgate.domain import Caller, ReviewKind, Role
from vendorgate.domain.base import utc_now

ISSUER = "test-issuer"
AUDIENCE = "vendorgate-api"


def claims(**overrides: Any) -> dict[str, Any]:
    now = utc_now()
    base: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "lena@halden.example",
        "roles": ["approver"],
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    return {k: v for k, v in (base | overrides).items() if v is not None}


@pytest.fixture
def sign(key_dir: Path) -> Any:
    private = (key_dir / ISSUER_PRIVATE_KEY).read_bytes()
    return lambda **overrides: jwt.encode(claims(**overrides), private, algorithm="RS256")


@pytest.fixture
def verifier(key_dir: Path) -> TokenVerifier:
    return TokenVerifier(
        (key_dir / ISSUER_PUBLIC_KEY).read_bytes(), issuer=ISSUER, audience=AUDIENCE, leeway_s=0
    )


def test_valid_token_names_the_caller_and_known_roles(verifier: TokenVerifier, sign: Any) -> None:
    caller = verifier.verify(sign(roles=["approver", "requester", "billing-admin"]))

    assert caller == Caller(
        sub="lena@halden.example", roles=frozenset({Role.APPROVER, Role.REQUESTER})
    )


def test_token_without_roles_has_none(verifier: TokenVerifier, sign: Any) -> None:
    assert verifier.verify(sign(roles=None)).roles == frozenset()


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"exp": utc_now() - timedelta(seconds=1)}, "ExpiredSignatureError"),
        ({"aud": "another-service"}, "InvalidAudienceError"),
        ({"iss": "someone-else"}, "InvalidIssuerError"),
        ({"sub": None}, "MissingRequiredClaimError"),
        ({"exp": None}, "MissingRequiredClaimError"),
        ({"roles": "approver"}, "roles claim must be a list"),
    ],
)
def test_rejects_bad_claims(
    verifier: TokenVerifier, sign: Any, overrides: dict[str, Any], reason: str
) -> None:
    with pytest.raises(InvalidTokenError, match=reason):
        verifier.verify(sign(**overrides))


def test_rejects_a_token_signed_by_another_key(verifier: TokenVerifier, key_dir: Path) -> None:
    forged = jwt.encode(claims(), (key_dir / SERVICE_PRIVATE_KEY).read_bytes(), algorithm="RS256")

    with pytest.raises(InvalidTokenError, match="InvalidSignatureError"):
        verifier.verify(forged)


def test_rejects_unsigned_and_symmetric_tokens(verifier: TokenVerifier, key_dir: Path) -> None:
    unsigned = jwt.encode(claims(), "", algorithm="none")
    # The classic confusion: HS256 "signed" with the public key as the secret.
    # PyJWT refuses to build one, so it is assembled by hand.
    public_as_secret = hs256(claims(), (key_dir / ISSUER_PUBLIC_KEY).read_bytes())

    for token in (unsigned, public_as_secret, "not-a-jwt"):
        with pytest.raises(InvalidTokenError):
            verifier.verify(token)


def hs256(payload: dict[str, Any], secret: bytes) -> str:
    def part(value: dict[str, Any]) -> bytes:
        raw = json.dumps(value, default=lambda d: int(d.timestamp())).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    signing_input = part({"alg": "HS256", "typ": "JWT"}) + b"." + part(payload)
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()


def test_delegated_token_acts_for_the_user_and_one_agent(key_dir: Path) -> None:
    issuer = ServiceTokenIssuer((key_dir / SERVICE_PRIVATE_KEY).read_bytes(), ttl_s=300)
    caller = Caller(sub="mira@halden.example", roles=frozenset({Role.REQUESTER}))

    token = issuer.for_agent(ReviewKind.CONTRACT, caller)

    decoded = jwt.decode(
        token,
        (key_dir / SERVICE_PUBLIC_KEY).read_bytes(),
        algorithms=["RS256"],
        audience=agent_audience(ReviewKind.CONTRACT),
    )
    assert decoded["sub"] == "mira@halden.example"
    assert decoded["act"] == {"sub": "vendorgate-orchestrator"}
    assert decoded["roles"] == ["requester"]
    assert decoded["exp"] - decoded["iat"] == 300
    with pytest.raises(jwt.InvalidAudienceError):
        jwt.decode(
            token,
            (key_dir / SERVICE_PUBLIC_KEY).read_bytes(),
            algorithms=["RS256"],
            audience=agent_audience(ReviewKind.POLICY),
        )


def test_keys_of_the_wrong_kind_are_refused(key_dir: Path) -> None:
    with pytest.raises(ValueError, match="public key"):
        TokenVerifier(
            (key_dir / ISSUER_PRIVATE_KEY).read_bytes(),
            issuer=ISSUER,
            audience=AUDIENCE,
            leeway_s=0,
        )
