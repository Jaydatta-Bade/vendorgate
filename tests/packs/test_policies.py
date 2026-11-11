"""Policies have no loader in VendorGate; AnchorAG ingests them (ADR-0008).

These checks keep the documents citable: one title and a unique policy id each.
"""

import re

from vendorgate.packs import DEFAULT_DATA_DIR

POLICY_ID = re.compile(r"^Policy ID: (POL-[A-Z]+-\d{3}) ", re.MULTILINE)


def test_each_policy_has_a_title_and_unique_id() -> None:
    policies = sorted((DEFAULT_DATA_DIR / "policies").glob("*.md"))
    ids = []
    for path in policies:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("# "), path.name
        match = POLICY_ID.search(text)
        assert match, path.name
        ids.append(match.group(1))

    assert len(policies) == 4
    assert len(set(ids)) == len(ids)
