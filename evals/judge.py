"""LLM-as-judge for the quality of findings' rationale (rubric in evals/rubrics/).

One call per review grades all its findings, which keeps the judge's cost
to one call per case. The judge uses a stronger model than the system under
test, and its agreement with human ratings is checked separately.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from vendorgate.domain import VendorRequest
from vendorgate.guardrails import fence_untrusted
from vendorgate.llm import StructuredLLM

RUBRICS = Path(__file__).parent / "rubrics"


class FindingGrade(BaseModel):
    score: int = Field(ge=1, le=5)
    reason: str


class Grades(BaseModel):
    grades: list[FindingGrade]


@dataclass(frozen=True, slots=True)
class Judgement:
    """Mean score over the findings (None if there were none), the grades, and the call's tokens."""

    mean: float | None
    grades: list[dict[str, Any]]
    input_tokens: int
    output_tokens: int


class RationaleJudge:
    """Grades a review's findings against the rationale rubric."""

    def __init__(self, llm: StructuredLLM, *, rubric_version: str = "v1") -> None:
        self._llm = llm
        self._rubric = (RUBRICS / f"rationale_{rubric_version}.md").read_text(encoding="utf-8")
        self.model = llm.model

    async def grade(self, request: VendorRequest, findings: list[dict[str, Any]]) -> Judgement:
        """Grade `findings`; a review with no findings is not graded."""
        if not findings:
            return Judgement(None, [], 0, 0)
        listing = json.dumps(
            [
                {
                    "category": f["category"],
                    "severity": f["severity"],
                    "explanation": f["summary"],
                    "evidence": f["citation"],
                }
                for f in findings
            ],
            indent=2,
        )
        context = request.model_dump_json(
            include={"vendor_name", "product_name", "use_case", "data_categories", "annual_cost"},
            indent=2,
        )
        user = "\n\n".join(
            [
                fence_untrusted(context, label="vendor_request"),
                fence_untrusted(listing, label="findings"),
            ]
        )
        result = await self._llm.call(system=self._rubric, user=user, output=Grades)
        grades = result.output.grades
        if len(grades) != len(findings):
            raise ValueError(f"judge graded {len(grades)} of {len(findings)} findings")
        return Judgement(
            mean=sum(g.score for g in grades) / len(grades),
            grades=[g.model_dump() for g in grades],
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
