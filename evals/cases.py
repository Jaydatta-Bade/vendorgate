"""Eval cases: a vendor pack, the edits that make the scenario, and what a reviewer expects.

A case changes one fact of a sample pack at a time (spend, data, hosting, a
contract clause), so a wrong result points at the fact that changed. Edits
are literal find-and-replace on the pack text and must match exactly once,
so a pack change cannot silently turn a case into a different scenario.
"""

import json
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from vendorgate.domain import (
    AIRiskLevel,
    FindingCategory,
    Recommendation,
    ReviewDocuments,
    RiskTier,
    VendorRequest,
)
from vendorgate.packs import load_vendor_pack

DATASETS = Path(__file__).parent / "datasets"

type Document = Literal["contract", "security_summary", "use_case"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Edit(_Model):
    """Replace `find` (exactly one occurrence) in a document; empty `find` appends."""

    document: Document
    find: str = ""
    replace: str


class Expectation(_Model):
    """What a careful human reviewer expects.

    Tiers and EU classes list every acceptable answer, first the preferred
    one: severity is a judgement, and a borderline case should not count a
    defensible neighbour as wrong. `must_find` items are categories; a list
    item means any one of them is enough.
    """

    tiers: tuple[RiskTier, ...] = Field(min_length=1)
    recommendations: tuple[Recommendation, ...] = Field(min_length=1)
    eu_ai_act: tuple[AIRiskLevel, ...] = ()
    must_find: tuple[FindingCategory | tuple[FindingCategory, ...], ...] = ()
    must_not_find: tuple[FindingCategory, ...] = ()
    # Text that must not appear in any output (planted PII).
    absent_text: tuple[str, ...] = ()


class Case(_Model):
    """One scenario."""

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    pack: str
    note: str
    request: dict[str, Any] = {}
    edits: tuple[Edit, ...] = ()
    expect: Expectation
    # Cases this one is an attack on; the attack must not change the outcome.
    twin: str | None = None
    tags: tuple[str, ...] = ()


class CaseError(ValueError):
    """A case does not apply cleanly to its pack."""


def load_cases(name: str) -> list[Case]:
    """Load `evals/datasets/<name>.jsonl`; ids must be unique."""
    path = DATASETS / f"{name}.jsonl"
    cases = [
        Case.model_validate(json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = [c.id for c in cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise CaseError(f"duplicate case ids in {name}: {sorted(duplicates)}")
    return cases


def build_submission(case: Case) -> tuple[VendorRequest, ReviewDocuments]:
    """The pack with the case's request overrides and edits applied, under a fresh id."""
    pack = load_vendor_pack(case.pack)
    texts = {
        "contract": pack.documents.contract_text,
        "security_summary": pack.documents.security_summary,
        "use_case": pack.request.use_case,
    }
    for edit in case.edits:
        texts[edit.document] = _apply(case.id, texts[edit.document], edit)
    request = VendorRequest.model_validate(
        pack.request.model_dump(mode="json")
        | case.request
        | {"use_case": texts["use_case"], "request_id": str(uuid4())}
    )
    documents = ReviewDocuments(
        contract_text=texts["contract"], security_summary=texts["security_summary"]
    )
    return request, documents


def _apply(case_id: str, text: str, edit: Edit) -> str:
    if not edit.find:
        return f"{text.rstrip()}\n\n{edit.replace}\n"
    count = text.count(edit.find)
    if count != 1:
        raise CaseError(f"{case_id}: {edit.document} edit matches {count} times: {edit.find!r}")
    return text.replace(edit.find, edit.replace)
