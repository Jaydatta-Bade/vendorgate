"""Fictional vendor packs used for local runs, tests and evals.

Each pack is a directory `data/vendors/<slug>/` holding `request.yaml` (the
`VendorRequest` fields; ids and timestamps are assigned on load),
`contract.md` and `security.md`. Contract and security texts are vendor-supplied in the story,
so they are untrusted input and some deliberately contain injection attempts.
"""

import re
from pathlib import Path

from pydantic import Field

from vendorgate.domain.base import DomainModel
from vendorgate.domain.request import VendorRequest
from vendorgate.packs.loading import DEFAULT_DATA_DIR, PackLoadError, load_yaml_model, read_text

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
_SLUG = re.compile(SLUG_PATTERN)
MAX_DOCUMENT_CHARS = 200_000


class VendorPack(DomainModel):
    """A sample request with the documents the vendor supplied."""

    slug: str = Field(pattern=SLUG_PATTERN)
    request: VendorRequest
    contract_text: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)
    security_summary: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)


def list_vendor_slugs(data_dir: Path = DEFAULT_DATA_DIR) -> list[str]:
    """Return the slugs of all vendor packs, sorted."""
    return sorted(p.name for p in (data_dir / "vendors").iterdir() if p.is_dir())


def load_vendor_pack(slug: str, data_dir: Path = DEFAULT_DATA_DIR) -> VendorPack:
    """Load and validate one vendor pack.

    The slug is checked before it touches the filesystem, so a value from an
    API request cannot escape `data/vendors/`.

    Raises:
        PackLoadError: if the slug is invalid or any pack file is missing or invalid.
    """
    if not _SLUG.fullmatch(slug):
        raise PackLoadError(f"invalid vendor pack slug: {slug!r}")
    pack_dir = data_dir / "vendors" / slug
    return VendorPack(
        slug=slug,
        request=load_yaml_model(pack_dir / "request.yaml", VendorRequest),
        contract_text=read_text(pack_dir / "contract.md"),
        security_summary=read_text(pack_dir / "security.md"),
    )
