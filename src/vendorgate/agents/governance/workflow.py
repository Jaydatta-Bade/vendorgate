"""The AI Governance review: one structured LLM call, then deterministic checks.

The model only judges which pack criteria are at issue and why. Severity,
category and citation come from the pack (data, ADR-0006), unknown criterion
ids are dropped, and the EU risk class is never lower than the criteria the
model itself flagged.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from vendorgate.agents.common import AgentBudget, ReviewFailedError
from vendorgate.common.logging import get_logger
from vendorgate.domain import (
    AIRiskLevel,
    Caller,
    Citation,
    CitationSource,
    Framework,
    ReviewFinding,
    ReviewKind,
    ReviewTask,
)
from vendorgate.domain.findings import MAX_SUMMARY_CHARS
from vendorgate.guardrails import fence_untrusted
from vendorgate.llm import StructuredLLM
from vendorgate.packs.frameworks import FrameworkCriterion, FrameworkPack

log = get_logger(__name__)

# Most to least restrictive.
_RISK_ORDER = (
    AIRiskLevel.PROHIBITED,
    AIRiskLevel.HIGH,
    AIRiskLevel.LIMITED,
    AIRiskLevel.MINIMAL,
    AIRiskLevel.NOT_AI,
)


class Issue(BaseModel):
    """A criterion the request matches (classification) or does not evidence (safeguard)."""

    criterion_id: str
    explanation: str = Field(description="One or two sentences, grounded in the request.")


class FrameworkDraft(BaseModel):
    """The model's view of one framework."""

    framework: Framework
    summary: str = Field(description="Two or three sentences on the use under this framework.")
    issues: list[Issue]
    vendor_certified: bool | None = Field(
        default=None, description="ISO/IEC 42001 only: does the vendor state certification?"
    )


class GovernanceDraft(BaseModel):
    """What the model returns; turned into an `AIGovernanceAssessment` payload in code."""

    ai_risk_level: AIRiskLevel
    frameworks: list[FrameworkDraft]


class GovernanceReview:
    """Callable workflow for `ReviewExecutor`."""

    def __init__(
        self, llm: StructuredLLM, packs: Mapping[Framework, FrameworkPack], system_prompt: str
    ) -> None:
        self._llm = llm
        self._packs = packs
        self._system = system_prompt + "\n\n" + _describe_packs(packs)

    async def __call__(
        self, task: ReviewTask, budget: AgentBudget, caller: Caller
    ) -> dict[str, Any]:
        """Assess `task` and return an AI Governance payload (see `validate_ai_governance`)."""
        budget.before_call()
        result = await self._llm.call(
            system=self._system, user=_user_message(task), output=GovernanceDraft
        )
        budget.record(input_tokens=result.input_tokens, output_tokens=result.output_tokens)
        return self._payload(result.output)

    def _payload(self, draft: GovernanceDraft) -> dict[str, Any]:
        by_framework = {d.framework: d for d in draft.frameworks}
        missing = sorted(set(self._packs) - set(by_framework))
        if missing:
            raise ReviewFailedError(f"model did not assess {missing}")

        flagged: list[FrameworkCriterion] = []
        results = []
        for framework, pack in self._packs.items():
            frame = by_framework[framework]
            criteria = {c.id: c for c in pack.criteria}
            findings = []
            for issue in frame.issues:
                criterion = criteria.get(issue.criterion_id)
                if criterion is None:
                    log.warning("unknown_criterion_dropped", criterion_id=issue.criterion_id[:80])
                    continue
                flagged.append(criterion)
                findings.append(_finding(framework, criterion, issue.explanation))
            results.append(
                {
                    "framework": str(framework),
                    "summary": frame.summary[:2_000] or "No summary given.",
                    "findings": [f.model_dump(mode="json") for f in findings],
                    "vendor_certified": (
                        frame.vendor_certified if framework is Framework.ISO_42001 else None
                    ),
                }
            )
        level = _at_least(draft.ai_risk_level, [c.ai_risk_level for c in flagged])
        if level is AIRiskLevel.NOT_AI:
            # Governance criteria do not apply to a system that is not AI.
            for result in results:
                result["findings"] = []
        return {"ai_risk_level": str(level), "results": results}


def _finding(
    framework: Framework, criterion: FrameworkCriterion, explanation: str
) -> ReviewFinding:
    summary = f"{criterion.title}: {explanation.strip()}"
    return ReviewFinding(
        review=ReviewKind.AI_GOVERNANCE,
        category=criterion.category,
        severity=criterion.severity_if_unmet,
        summary=summary[:MAX_SUMMARY_CHARS],
        framework=framework,
        citation=Citation(
            source=CitationSource.FRAMEWORK,
            source_id=f"{framework}/{criterion.id} ({criterion.reference})"[:200],
        ),
    )


def _at_least(level: AIRiskLevel, flagged: list[AIRiskLevel | None]) -> AIRiskLevel:
    """The stricter of the model's class and any class a flagged criterion implies."""
    candidates = [level, *(f for f in flagged if f is not None)]
    return min(candidates, key=_RISK_ORDER.index)


def _describe_packs(packs: Mapping[Framework, FrameworkPack]) -> str:
    """The criteria as reference text for the system prompt (trusted, versioned data)."""
    lines = ["# Framework criteria"]
    for pack in packs.values():
        lines.append(f"\n## {pack.framework}: {pack.name} (pack {pack.version})")
        for c in pack.criteria:
            kind = f"classification -> {c.ai_risk_level}" if c.ai_risk_level else "safeguard"
            lines.append(f"- `{c.id}` [{c.reference}; {kind}] {c.title}. {c.description}")
    return "\n".join(lines)


def _user_message(task: ReviewTask) -> str:
    request = task.request.model_dump_json(
        include={
            "vendor_name",
            "product_name",
            "use_case",
            "data_categories",
            "declares_ai_use",
            "user_count",
        },
        indent=2,
    )
    parts = [fence_untrusted(request, label="vendor_request")]
    if task.parsed is not None:
        parts.append(fence_untrusted(task.parsed.model_dump_json(indent=2), label="parsed_request"))
    parts.append(fence_untrusted(task.documents.security_summary, label="security_summary"))
    return "\n\n".join(parts)
