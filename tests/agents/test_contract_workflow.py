from typing import Any

import pytest

from tests.agents.fake_clauselens import segment
from tests.factories import vendor_request
from tests.llm import ScriptedLLM
from vendorgate.agents.common import AgentBudget, ReviewFailedError
from vendorgate.agents.contract.clauselens import Clause, Span
from vendorgate.agents.contract.workflow import ContractReview
from vendorgate.domain import Caller, FindingCategory, ReviewDocuments, ReviewTask, Severity
from vendorgate.domain.findings import MAX_QUOTE_CHARS
from vendorgate.guardrails import validate_contract_review

CONTRACT = (
    "1. Term. Twelve months, renewing automatically unless cancelled 90 days before.\n\n"
    "2. Liability. The vendor's total liability is capped at fees paid in the prior month.\n\n"
    "3. Notices. Notices are sent by email to the addresses on the order form."
)
TASK = ReviewTask(
    request=vendor_request(),
    documents=ReviewDocuments(contract_text=CONTRACT, security_summary="SOC 2 Type II."),
    parsed=None,
)
CALLER = Caller(sub="mira@halden.example")


class FakeTools:
    """ClauseTools in memory; `reject` marks quotes the verifier refuses."""

    def __init__(self, *, reject: frozenset[str] = frozenset()) -> None:
        self.reject = reject
        self.users: list[str] = []
        self.verified: list[Span] = []

    async def segment(self, text: str, *, user: str) -> list[Clause]:
        self.users.append(user)
        return [Clause.model_validate(c.model_dump()) for c in segment(text)]

    async def verify(self, text: str, spans: list[Span], *, user: str) -> list[bool]:
        self.users.append(user)
        self.verified.extend(spans)
        return [
            text[s.char_start : s.char_end] == s.quoted_text
            and s.quoted_text[:2] not in self.reject
            for s in spans
        ]


def risky(*clauses: tuple[str, str, str]) -> dict[str, Any]:
    return {
        "risky_clauses": [
            {"clause_id": cid, "category": cat, "severity": sev, "explanation": f"Risk in {cid}."}
            for cid, cat, sev in clauses
        ]
    }


def contract_review(
    tools: FakeTools, *replies: dict[str, Any], max_clauses: int = 50
) -> tuple[ContractReview, ScriptedLLM]:
    scripted = ScriptedLLM(*replies)
    return ContractReview(scripted.llm, tools, "Review.", max_clauses=max_clauses), scripted


def budget() -> AgentBudget:
    return AgentBudget(max_llm_calls=2, max_output_tokens=10_000)


async def test_findings_quote_the_clause_verbatim_with_offsets() -> None:
    tools = FakeTools()
    review, scripted = contract_review(
        tools,
        risky(
            ("cl_001", "auto_renewal", "medium"),
            ("cl_002", "liability_cap", "high"),
            ("cl_999", "indemnity", "high"),
        ),
    )

    payload = await review(TASK, budget(), CALLER)

    findings = validate_contract_review(payload).value.findings
    assert [(f.category, f.severity) for f in findings] == [
        (FindingCategory.AUTO_RENEWAL, Severity.MEDIUM),
        (FindingCategory.LIABILITY_CAP, Severity.HIGH),
    ]
    liability = findings[1].citation
    assert liability.quote is not None
    assert liability.quote.startswith("2. Liability.")
    assert CONTRACT[liability.start : liability.end] == liability.quote
    assert tools.users == [CALLER.sub, CALLER.sub]
    user_message = scripted.requests[0]["messages"][0]["content"]
    assert "[cl_002]" in user_message
    assert user_message.count("<untrusted-") == 2


async def test_quotes_that_fail_verification_are_dropped() -> None:
    tools = FakeTools(reject=frozenset({"2."}))
    review, _ = contract_review(
        tools, risky(("cl_001", "auto_renewal", "low"), ("cl_002", "liability_cap", "high"))
    )

    payload = await review(TASK, budget(), CALLER)

    assert [f["category"] for f in payload["findings"]] == ["auto_renewal"]


async def test_no_risky_clauses_means_no_findings_and_no_verify_call() -> None:
    tools = FakeTools()
    review, _ = contract_review(tools, risky())

    assert await review(TASK, budget(), CALLER) == {"findings": []}
    assert tools.verified == []


async def test_long_clauses_are_quoted_up_to_the_citation_limit() -> None:
    long_text = "1. Data. " + "The vendor keeps logs. " * 200
    task = TASK.model_copy(
        update={"documents": ReviewDocuments(contract_text=long_text, security_summary="x")}
    )
    review, _ = contract_review(FakeTools(), risky(("cl_001", "data_retention", "medium")))

    payload = await review(task, budget(), CALLER)

    citation = payload["findings"][0]["citation"]
    assert len(citation["quote"]) == MAX_QUOTE_CHARS
    assert citation["end"] - citation["start"] == MAX_QUOTE_CHARS


@pytest.mark.parametrize(
    ("text", "max_clauses", "reason"),
    [
        ("   ", 50, "found no clauses"),
        (CONTRACT, 2, "3 clauses; one review handles 2"),
    ],
)
async def test_contracts_it_cannot_read_fail_the_review(
    text: str, max_clauses: int, reason: str
) -> None:
    class Empty(FakeTools):
        async def segment(self, text: str, *, user: str) -> list[Clause]:
            return [] if not text.strip() else await super().segment(text, user=user)

    task = TASK.model_copy(
        update={
            "documents": ReviewDocuments.model_construct(contract_text=text, security_summary="x")
        }
    )
    review, scripted = contract_review(Empty(), max_clauses=max_clauses)

    with pytest.raises(ReviewFailedError, match=reason):
        await review(task, budget(), CALLER)
    assert scripted.requests == []
