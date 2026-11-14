"""Local development identity: key pairs and signed tokens for `make dev-token`.

A stand-in for a real identity provider. Never used when `app_env` is prod.
"""

from datetime import timedelta
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from vendorgate.auth.tokens import ALGORITHM
from vendorgate.domain import Role
from vendorgate.domain.base import utc_now

ISSUER_PRIVATE_KEY = "jwt_issuer_private.pem"
ISSUER_PUBLIC_KEY = "jwt_public.pem"
SERVICE_PRIVATE_KEY = "service_private.pem"
SERVICE_PUBLIC_KEY = "service_public.pem"

_KEY_BITS = 3072


def write_dev_keys(directory: Path, *, overwrite: bool = False) -> list[Path]:
    """Create the dev issuer and service key pairs; private keys are owner-only.

    Raises:
        FileExistsError: if keys exist and `overwrite` is false.
    """
    pairs = [
        (ISSUER_PRIVATE_KEY, ISSUER_PUBLIC_KEY),
        (SERVICE_PRIVATE_KEY, SERVICE_PUBLIC_KEY),
    ]
    existing = [directory / name for pair in pairs for name in pair if (directory / name).exists()]
    if existing and not overwrite:
        raise FileExistsError(f"keys already exist: {', '.join(map(str, existing))}")
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for private_name, public_name in pairs:
        key = rsa.generate_private_key(public_exponent=65537, key_size=_KEY_BITS)
        private_path, public_path = directory / private_name, directory / public_name
        private_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        private_path.chmod(0o600)
        public_path.write_bytes(
            key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        written += [private_path, public_path]
    return written


def dev_token(
    private_key_pem: bytes,
    *,
    sub: str,
    roles: list[Role],
    issuer: str,
    audience: str,
    ttl: timedelta,
) -> str:
    """Sign a caller token as the dev issuer would."""
    key = load_pem_private_key(private_key_pem, password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("the dev issuer key must be an RSA private key")
    now = utc_now()
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": sub,
        "roles": sorted(roles),
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(claims, key, algorithm=ALGORITHM)
