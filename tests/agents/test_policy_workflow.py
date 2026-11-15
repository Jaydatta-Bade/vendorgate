from typing import Any

import pytest

from tests.agents.fake_anchorag import CHUNKS, PROCUREMENT, SECURITY
from tests.factories import vendor_request
from tests.llm import ScriptedLLM
from vendorgate.agents.common import AgentBudget, ReviewFailedError
from vendorgate.agents.policy.anchorag import PolicyChunk
from vendorgate.agents.policy.workflow import PolicyReview
from vendorgate.domain import Caller, FindingCategory, ReviewDocuments, ReviewTask, Severity
from vendorgate.guardrails import validate_policy_review

TASK = ReviewTask(
    request=vendor_request(annual_cost="48000.00", data_categories={"personal"}),
    documents=ReviewDocuments(
        contract_text="Standard terms.",
        security_summary="ISO 27001 certified. Breach notice 7 days.",
    ),
    parsed=None,
)
CALLER = Caller(sub="mira@halden.example")
SPEND, CERTIFICATION, INCIDENTS = (PolicyChunk.model_validate(c.model_dump()) for c in CHUNKS)
# The rule as the model tends to return it: the hard line breaks reflowed.
SPEND_RULE = "3.2 Annual cost above EUR 10,000 and up to EUR 100,000 also needs approval"
BREACH_RULE = "4.1 Vendors must notify Halden Group of a personal data breach within 48 hours"


class FakeIndex:
    """PolicySearch in memory: each query maps to the passages it returns."""

    def __init__(self, answers: dict[str, list[PolicyChunk]]) -> None:
        self.answers = answers
        self.queries: list[str] = []
        self.users: set[str] = set()

    async def search(self, query: str, *, k: int, user: str) -> list[PolicyChunk]:
        self.queries.append(query)
        self.users.add(user)
        return self.answers.get(query, [])[:k]


def scored(chunk: PolicyChunk, score: float) -> PolicyChunk:
    return chunk.model_copy(update={"score": score})


def plan(*queries: str) -> dict[str, Any]:
    return {"queries": list(queries)}


def issue(chunk_id: int, category: str, quote: str, severity: str = "medium") -> dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "category": category,
        "severity": severity,
        "explanation": f"Falls short of chunk {chunk_id}.",
        "quote": quote,
    }


def assessment(*issues: dict[str, Any], uncovered: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"issues": list(issues), "uncovered_topics": list(uncovered)}


def policy_review(
    index: FakeIndex, *replies: dict[str, Any], max_queries: int = 6
) -> tuple[PolicyReview, ScriptedLLM]:
    scripted = ScriptedLLM(*replies)
    review = PolicyReview(
        scripted.llm,
        index,
        "Review.",
        max_queries=max_queries,
        results_per_query=5,
        min_relevance=0.05,
    )
    return review, scripted


def budget(calls: int = 3) -> AgentBudget:
    return AgentBudget(max_llm_calls=calls, max_output_tokens=10_000)


def excerpts_sent(scripted: ScriptedLLM, call: int) -> str:
    content: str = scripted.requests[call]["messages"][0]["content"]
    return content


async def test_findings_cite_the_policy_section_with_a_checked_quote() -> None:
    index = FakeIndex({"spend approval": [scored(SPEND, 0.4), scored(INCIDENTS, 0.01)]})
    review, scripted = policy_review(
        index,
        plan("spend approval"),
        assessment(issue(11, "spend_approval", SPEND_RULE, "medium")),
    )

    payload = await review(TASK, budget(), CALLER)

    (finding,) = validate_policy_review(payload).value.findings
    assert (finding.category, finding.severity) == (FindingCategory.SPEND_APPROVAL, Severity.MEDIUM)
    assert finding.citation.source_id == f"{PROCUREMENT} § 3. Spend approval"
    assert finding.citation.quote == SPEND_RULE
    assert index.users == {CALLER.sub}
    assessed = excerpts_sent(scripted, 1)
    assert "[chunk 11]" in assessed
    assert "[chunk 24]" not in assessed  # below the relevance threshold
    assert assessed.count("<untrusted-") == 3
    assert len(scripted.requests) == 2


@pytest.mark.parametrize(
    "bad_issue",
    [
        issue(11, "spend_approval", "Annual cost above EUR 1,000 needs CFO approval"),
        issue(24, "breach_notification", BREACH_RULE),  # chunk was never retrieved
        issue(11, "spend_approval", "   "),
    ],
)
async def test_issues_whose_quote_is_not_in_the_cited_passage_are_dropped(
    bad_issue: dict[str, Any],
) -> None:
    index = FakeIndex({"spend": [scored(SPEND, 0.4)]})
    review, _ = policy_review(
        index, plan("spend"), assessment(bad_issue, issue(11, "spend_approval", SPEND_RULE))
    )

    payload = await review(TASK, budget(), CALLER)

    assert [f["citation"]["quote"] for f in payload["findings"]] == [SPEND_RULE]


async def test_no_relevant_policy_text_fails_the_review() -> None:
    index = FakeIndex({"spend": [scored(SPEND, 0.01)]})
    review, scripted = policy_review(index, plan("spend", "  "))

    with pytest.raises(ReviewFailedError, match="no policy passage"):
        await review(TASK, budget(), CALLER)
    assert index.queries == ["spend"]
    assert len(scripted.requests) == 1


async def test_uncovered_topics_get_one_follow_up_search_and_reassessment() -> None:
    index = FakeIndex(
        {
            "spend": [scored(SPEND, 0.4)],
            "breach notification": [scored(INCIDENTS, 0.5), scored(SPEND, 0.4)],
        }
    )
    review, scripted = policy_review(
        index,
        plan("spend"),
        assessment(uncovered=("breach notification",)),
        assessment(
            issue(24, "breach_notification", BREACH_RULE, "high"),
            uncovered=("still more",),
        ),
    )

    payload = await review(TASK, budget(), CALLER)

    (finding,) = payload["findings"]
    assert finding["citation"]["source_id"] == f"{SECURITY} § 4. Incidents"
    assert index.queries == ["spend", "breach notification"]  # no second follow-up
    assert "[chunk 24]" in excerpts_sent(scripted, 2)
    assert len(scripted.requests) == 3


async def test_follow_up_is_skipped_when_it_finds_nothing_new() -> None:
    index = FakeIndex({"spend": [scored(SPEND, 0.4)], "again": [scored(SPEND, 0.4)]})
    review, scripted = policy_review(index, plan("spend"), assessment(uncovered=("again",)))

    assert await review(TASK, budget(), CALLER) == {"findings": []}
    assert len(scripted.requests) == 2


async def test_follow_up_is_skipped_when_no_llm_call_is_left() -> None:
    index = FakeIndex({"spend": [scored(SPEND, 0.4)]})
    review, _ = policy_review(index, plan("spend"), assessment(uncovered=("breach",)))

    assert await review(TASK, budget(calls=2), CALLER) == {"findings": []}
    assert index.queries == ["spend"]


async def test_queries_are_capped_and_trimmed() -> None:
    index = FakeIndex({"a": [scored(SPEND, 0.4)]})
    review, _ = policy_review(
        index, plan(" a ", "", "b", "c", "x" * 1_200), assessment(), max_queries=3
    )

    await review(TASK, budget(), CALLER)

    assert index.queries == ["a", "b", "c"]
