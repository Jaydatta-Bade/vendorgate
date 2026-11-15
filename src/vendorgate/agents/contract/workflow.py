"""The Contract Risk review: segment, classify with one LLM call, verify the quotes.

The model only names risky clauses by id, with a category, severity and
reason. Quotes and offsets come from ClauseLens's segmentation, never from
the model, and every quote is checked verbatim before it becomes a finding.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from vendorgate.agents.common import AgentBudget, ReviewFailedError
from vendorgate.agents.contract.clauselens import Clause, ClauseTools, Span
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

CONTRACT_SOURCE_ID = "contract"

# The contract part of the closed vocabulary (ADR-0009).
ContractCategory = Literal[
    "data_retention",
    "data_ownership",
    "training_on_customer_data",
    "liability_cap",
    "indemnity",
    "termination",
    "auto_renewal",
    "sub_processors",
    "audit_rights",
    "governing_law",
]


class RiskyClause(BaseModel):
    """One clause the model considers a risk to the buyer."""

    clause_id: str
    category: ContractCategory
    severity: Literal["low", "medium", "high", "critical"]
    explanation: str = Field(description="One or two sentences: why this is a risk for the buyer.")


class ContractDraft(BaseModel):
    """What the model returns."""

    risky_clauses: list[RiskyClause]


class ContractReview:
    """Callable workflow for `ReviewExecutor`."""

    def __init__(
        self, llm: StructuredLLM, tools: ClauseTools, system_prompt: str, *, max_clauses: int
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._system = system_prompt
        self._max_clauses = max_clauses

    async def __call__(
        self, task: ReviewTask, budget: AgentBudget, caller: Caller
    ) -> dict[str, Any]:
        """Review the contract and return a payload of the form `{"findings": [...]}`."""
        text = task.documents.contract_text
        clauses = await self._tools.segment(text, user=caller.sub)
        if not clauses:
            raise ReviewFailedError("ClauseLens found no clauses in the contract")
        if len(clauses) > self._max_clauses:
            raise ReviewFailedError(
                f"contract has {len(clauses)} clauses; one review handles {self._max_clauses}"
            )

        budget.before_call()
        result = await self._llm.call(
            system=self._system, user=_user_message(task, clauses), output=ContractDraft
        )
        budget.record(input_tokens=result.input_tokens, output_tokens=result.output_tokens)

        by_id = {c.id: c for c in clauses}
        chosen = [
            (r, by_id[r.clause_id]) for r in result.output.risky_clauses if r.clause_id in by_id
        ]
        unknown = len(result.output.risky_clauses) - len(chosen)
        if unknown:
            log.warning("unknown_clause_ids_dropped", count=unknown)
        if not chosen:
            return {"findings": []}

        spans = [_span(clause) for _, clause in chosen]
        verified = await self._tools.verify(text, spans, user=caller.sub)
        findings = [
            _finding(risk, span).model_dump(mode="json")
            for (risk, _), span, ok in zip(chosen, spans, verified, strict=True)
            if ok
        ]
        if len(findings) < len(chosen):
            log.warning("unverified_quotes_dropped", count=len(chosen) - len(findings))
        return {"findings": findings}


def _span(clause: Clause) -> Span:
    """The clause as a quote, cut to the citation limit from its start."""
    quote = clause.text[:MAX_QUOTE_CHARS]
    return Span(clause.char_start, clause.char_start + len(quote), quote)


def _finding(risk: RiskyClause, span: Span) -> ReviewFinding:
    return ReviewFinding(
        review=ReviewKind.CONTRACT,
        category=FindingCategory(risk.category),
        severity=Severity(risk.severity),
        summary=risk.explanation.strip()[:MAX_SUMMARY_CHARS] or "Risky clause.",
        citation=Citation(
            source=CitationSource.CONTRACT,
            source_id=CONTRACT_SOURCE_ID,
            quote=span.quoted_text,
            start=span.char_start,
            end=span.char_end,
        ),
    )


def _user_message(task: ReviewTask, clauses: list[Clause]) -> str:
    listing = "\n\n".join(f"[{c.id}]\n{c.text}" for c in clauses)
    context = task.request.model_dump_json(
        include={"vendor_name", "product_name", "use_case", "data_categories"}, indent=2
    )
    return "\n\n".join(
        [
            fence_untrusted(context, label="vendor_request"),
            fence_untrusted(listing, label="contract_clauses"),
        ]
    )
