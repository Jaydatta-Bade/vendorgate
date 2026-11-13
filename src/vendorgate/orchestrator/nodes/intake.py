"""First node: scan the (already redacted) submission and initialise state."""

from typing import Any

from vendorgate.domain import CitationSource
from vendorgate.guardrails import scan_for_injection
from vendorgate.orchestrator.state import GRAPH_VERSION, ReviewInput


def intake(state: ReviewInput) -> dict[str, Any]:
    """Flag suspected prompt injection and set every state key to a known value.

    Redaction happens before the graph starts (see `runner.py`), because
    LangGraph checkpoints the input before this node runs.
    """
    request, documents = state["request"], state["documents"]
    findings = [
        *scan_for_injection(request.use_case, source=CitationSource.REQUEST, source_id="use_case"),
        *scan_for_injection(
            documents.contract_text, source=CitationSource.CONTRACT, source_id="contract"
        ),
        *scan_for_injection(
            documents.security_summary,
            source=CitationSource.SECURITY_SUMMARY,
            source_id="security_summary",
        ),
    ]
    return {
        "graph_version": GRAPH_VERSION,
        "intake_findings": findings,
        "parsed": None,
        "contract_review": None,
        "policy_review": None,
        "ai_governance_review": None,
        "findings": [],
        "score": None,
        "decision": None,
    }
