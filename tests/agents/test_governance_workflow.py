from typing import Any

import pytest

from tests.factories import vendor_request
from tests.llm import ScriptedLLM
from vendorgate.agents.common import AgentBudget, BudgetExceededError, ReviewFailedError
from vendorgate.agents.governance.workflow import GovernanceReview
from vendorgate.domain import (
    AIRiskLevel,
    Caller,
    Framework,
    ReviewDocuments,
    ReviewTask,
    Severity,
)
from vendorgate.guardrails import validate_ai_governance
from vendorgate.packs.frameworks import load_framework_pack

TASK = ReviewTask(
    request=vendor_request(use_case="Rank job applicants by predicted performance for recruiters."),
    documents=ReviewDocuments(
        contract_text="Contract.", security_summary="ISO/IEC 27001 certified. No AI audit."
    ),
    parsed=None,
)


def draft(level: str = "high", **issues: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "ai_risk_level": level,
        "frameworks": [
            {
                "framework": str(f),
                "summary": f"Assessed under {f}.",
                "issues": issues.get(str(f), []),
                "vendor_certified": False if f is Framework.ISO_42001 else None,
            }
            for f in Framework
        ],
    }


def review(*replies: dict[str, Any] | str) -> tuple[GovernanceReview, ScriptedLLM]:
    scripted = ScriptedLLM(*replies)
    packs = {f: load_framework_pack(f) for f in Framework}
    return GovernanceReview(scripted.llm, packs, "Assess."), scripted


CALLER = Caller(sub="mira@halden.example")


def budget() -> AgentBudget:
    return AgentBudget(max_llm_calls=2, max_output_tokens=10_000)


async def test_issues_become_findings_with_severity_and_citation_from_the_pack() -> None:
    reply = draft(
        eu_ai_act=[
            {"criterion_id": "high-risk-use", "explanation": "Ranks job applicants."},
            {"criterion_id": "made-up-criterion", "explanation": "Invented."},
        ]
    )
    governance, _ = review(reply)

    payload = await governance(TASK, budget(), CALLER)

    assessment = validate_ai_governance(payload)
    assert assessment.dropped == 0
    (finding,) = assessment.value.findings
    assert finding.severity is Severity.HIGH
    assert finding.framework is Framework.EU_AI_ACT
    assert finding.citation.source_id == "eu_ai_act/high-risk-use (Art. 6 and Annex III)"
    assert finding.summary.startswith("High-risk use case identified: Ranks job applicants.")
    assert assessment.value.result_for(Framework.ISO_42001).vendor_certified is False


async def test_risk_class_is_never_below_a_flagged_classification_criterion() -> None:
    reply = draft(
        "minimal",
        eu_ai_act=[
            {"criterion_id": "prohibited-practice", "explanation": "Infers emotions at work."}
        ],
    )
    governance, _ = review(reply)

    payload = await governance(TASK, budget(), CALLER)

    assert payload["ai_risk_level"] == AIRiskLevel.PROHIBITED


async def test_not_ai_tools_get_no_governance_findings() -> None:
    reply = draft(
        "not_ai", nist_ai_rmf=[{"criterion_id": "map-context", "explanation": "Undocumented."}]
    )
    governance, _ = review(reply)

    payload = await governance(TASK, budget(), CALLER)

    assert payload["ai_risk_level"] == AIRiskLevel.NOT_AI
    assert all(result["findings"] == [] for result in payload["results"])


async def test_a_framework_the_model_skipped_fails_the_review() -> None:
    reply = draft()
    reply["frameworks"].pop()
    governance, _ = review(reply)

    with pytest.raises(ReviewFailedError, match="did not assess"):
        await governance(TASK, budget(), CALLER)


async def test_untrusted_text_is_fenced_and_the_packs_are_in_the_system_prompt() -> None:
    governance, scripted = review(draft())

    await governance(TASK, budget(), CALLER)

    body = scripted.requests[0]
    user = body["messages"][0]["content"]
    assert user.count("<untrusted-") == 2
    assert "No AI audit." in user
    assert "requester" not in user
    assert "`prohibited-practice` [Art. 5; classification -> prohibited]" in body["system"]


async def test_calls_count_against_the_budget() -> None:
    governance, _ = review(draft(), draft())
    tight = AgentBudget(max_llm_calls=1, max_output_tokens=10_000)

    await governance(TASK, tight, CALLER)

    assert (tight.llm_calls, tight.output_tokens) == (1, 200)
    with pytest.raises(BudgetExceededError, match="call limit of 1"):
        await governance(TASK, tight, CALLER)
