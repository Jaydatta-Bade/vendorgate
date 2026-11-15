"""The Policy & Security review: plan searches, retrieve, assess, check coverage, cite.

A fixed workflow (ADR-0014, ADR-0015). The model writes the search queries
and judges the vendor against what comes back; code runs the searches,
drops weak matches, allows at most one follow-up round for topics the first
round missed, and keeps only findings whose quote is really in the policy
passage they cite.
"""

import asyncio
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from vendorgate.agents.common import AgentBudget, ReviewFailedError
from vendorgate.agents.policy.anchorag import MAX_QUERY_CHARS, PolicyChunk, PolicySearch
from vendorgate.common.logging import get_logger
from vendorgate.domain import (
    Caller,
    Citation,
    CitationSource,
    FindingCategory,
    ReviewFinding,
    ReviewKind,
    ReviewTask,
    Severity,
)
from vendorgate.domain.findings import MAX_QUOTE_CHARS, MAX_SUMMARY_CHARS
from vendorgate.guardrails import fence_untrusted
from vendorgate.llm import StructuredLLM

log = get_logger(__name__)

MAX_SOURCE_ID_CHARS = 200
_WHITESPACE = re.compile(r"\s+")

# The policy part of the closed vocabulary (ADR-0009).
PolicyCategory = Literal[
    "security_certification",
    "data_residency",
    "encryption",
    "access_control",
    "breach_notification",
    "personal_data_processing",
    "spend_approval",
    "missing_information",
]


class SearchPlan(BaseModel):
    """What the model returns when planning searches."""

    queries: list[str] = Field(
        description="Short searches for the policy rules this request touches, one topic each."
    )


class PolicyIssue(BaseModel):
    """One way the request or vendor falls short of a policy rule."""

    chunk_id: int = Field(description="The id of the policy excerpt that states the rule.")
    category: PolicyCategory
    severity: Literal["low", "medium", "high", "critical"]
    explanation: str = Field(description="One or two sentences: what falls short, and why.")
    quote: str = Field(description="The sentence stating the rule, copied exactly.")


class PolicyDraft(BaseModel):
    """What the model returns when assessing."""

    issues: list[PolicyIssue]
    uncovered_topics: list[str] = Field(
        description="Policy topics this request raises that no excerpt covers; empty if none."
    )


class PolicyReview:
    """Callable workflow for `ReviewExecutor`."""

    def __init__(
        self,
        llm: StructuredLLM,
        index: PolicySearch,
        system_prompt: str,
        *,
        max_queries: int,
        results_per_query: int,
        min_relevance: float,
    ) -> None:
        self._llm = llm
        self._index = index
        self._system = system_prompt
        self._max_queries = max_queries
        self._k = results_per_query
        self._min_relevance = min_relevance

    async def __call__(
        self, task: ReviewTask, budget: AgentBudget, caller: Caller
    ) -> dict[str, Any]:
        """Review the request against company policy; returns `{"findings": [...]}`."""
        plan = await self._ask(_planning_message(task), SearchPlan, budget)
        excerpts = await self._retrieve(plan.queries, caller)
        if not excerpts:
            raise ReviewFailedError("no policy passage was relevant enough to review against")

        draft = await self._ask(_assessment_message(task, excerpts), PolicyDraft, budget)
        # One follow-up round, and only if a call is left for the reassessment.
        if draft.uncovered_topics and budget.llm_calls < budget.max_llm_calls:
            more = await self._retrieve(draft.uncovered_topics, caller)
            new = {cid: chunk for cid, chunk in more.items() if cid not in excerpts}
            log.info("policy_follow_up_search", topics=len(draft.uncovered_topics), new=len(new))
            if new:
                excerpts |= new
                draft = await self._ask(_assessment_message(task, excerpts), PolicyDraft, budget)

        findings = [f for issue in draft.issues if (f := _finding(issue, excerpts)) is not None]
        dropped = len(draft.issues) - len(findings)
        if dropped:
            log.warning("ungrounded_policy_findings_dropped", count=dropped)
        return {"findings": [f.model_dump(mode="json") for f in findings]}

    async def _ask[T: BaseModel](self, user: str, output: type[T], budget: AgentBudget) -> T:
        budget.before_call()
        result = await self._llm.call(system=self._system, user=user, output=output)
        budget.record(input_tokens=result.input_tokens, output_tokens=result.output_tokens)
        return result.output

    async def _retrieve(self, queries: list[str], caller: Caller) -> dict[int, PolicyChunk]:
        """Run the searches in parallel; keep relevant passages, best score per id."""
        cleaned = [q.strip()[:MAX_QUERY_CHARS] for q in queries if q.strip()]
        batches = await asyncio.gather(
            *(
                self._index.search(q, k=self._k, user=caller.sub)
                for q in cleaned[: self._max_queries]
            )
        )
        kept: dict[int, PolicyChunk] = {}
        for chunk in (c for batch in batches for c in batch):
            if chunk.score < self._min_relevance:
                continue
            if chunk.chunk_id not in kept or chunk.score > kept[chunk.chunk_id].score:
                kept[chunk.chunk_id] = chunk
        return kept


def _finding(issue: PolicyIssue, excerpts: dict[int, PolicyChunk]) -> ReviewFinding | None:
    """A cited finding, or None when the quote is not in the excerpt it names.

    Policy text is hard-wrapped markdown and the model may reflow it, so the
    check ignores differences in whitespace only.
    """
    chunk = excerpts.get(issue.chunk_id)
    quote = _normalise(issue.quote)[:MAX_QUOTE_CHARS].strip()
    if chunk is None or not quote or quote not in _normalise(chunk.text):
        return None
    return ReviewFinding(
        review=ReviewKind.POLICY,
        category=FindingCategory(issue.category),
        severity=Severity(issue.severity),
        summary=issue.explanation.strip()[:MAX_SUMMARY_CHARS] or "Falls short of policy.",
        citation=Citation(source=CitationSource.POLICY, source_id=_source_id(chunk), quote=quote),
    )


def _source_id(chunk: PolicyChunk) -> str:
    """Document and section, which survive re-ingestion; chunk ids do not."""
    label = f"{chunk.document} § {chunk.section}" if chunk.section else chunk.document
    return label[:MAX_SOURCE_ID_CHARS]


def _normalise(text: str) -> str:
    return _WHITESPACE.sub(" ", text)


def _request_context(task: ReviewTask) -> str:
    request = task.request.model_dump_json(
        include={
            "vendor_name",
            "product_name",
            "use_case",
            "data_categories",
            "declares_ai_use",
            "user_count",
            "annual_cost",
            "currency",
        },
        indent=2,
    )
    parts = [
        fence_untrusted(request, label="vendor_request"),
        fence_untrusted(task.documents.security_summary, label="security_summary"),
    ]
    if task.parsed is not None:
        parts.append(fence_untrusted(task.parsed.model_dump_json(indent=2), label="parsed_request"))
    return "\n\n".join(parts)


def _planning_message(task: ReviewTask) -> str:
    return "Task: plan the policy searches.\n\n" + _request_context(task)


def _assessment_message(task: ReviewTask, excerpts: dict[int, PolicyChunk]) -> str:
    listing = "\n\n".join(
        f"[chunk {c.chunk_id}] {c.document}\n{c.text}"
        for c in sorted(excerpts.values(), key=lambda c: c.chunk_id)
    )
    return "\n\n".join(
        [
            "Task: assess the vendor against the policy excerpts.",
            _request_context(task),
            fence_untrusted(listing, label="policy_excerpts"),
        ]
    )
