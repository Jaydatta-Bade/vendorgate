"""Fan-in: merge every source of findings into one stable list."""

from typing import Any

from vendorgate.domain import ReviewFinding
from vendorgate.orchestrator.rules import SEVERITY_RANK
from vendorgate.orchestrator.state import ReviewState


def aggregate(state: ReviewState) -> dict[str, Any]:
    """Collect intake and review findings, drop duplicates, and order them.

    Branches finish in any order; sorting here makes the stored findings,
    the reasons the approver reads and the audit trail identical across runs.
    """
    reviews = (state["contract_review"], state["policy_review"], state["ai_governance_review"])
    collected = [
        *state["intake_findings"],
        *(f for review in reviews if review is not None for f in review.findings),
    ]
    unique = dict.fromkeys(collected)
    return {"findings": sorted(unique, key=_order)}


def _order(finding: ReviewFinding) -> tuple[int, str, str, str, int, str]:
    citation = finding.citation
    return (
        -SEVERITY_RANK[finding.severity],
        finding.review,
        finding.category,
        citation.source_id,
        citation.start or 0,
        finding.summary,
    )
