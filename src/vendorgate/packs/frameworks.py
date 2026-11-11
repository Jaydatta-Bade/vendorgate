"""AI governance framework packs (ADR-0006).

A pack paraphrases a framework into checkable criteria. It is not the legal
or standard text, and it is not legal advice.
"""

from pathlib import Path
from typing import Self

from pydantic import Field, HttpUrl, model_validator

from vendorgate.domain.base import DomainModel
from vendorgate.domain.enums import AIRiskLevel, FindingCategory, Framework, Severity
from vendorgate.packs.loading import DEFAULT_DATA_DIR, PackLoadError, load_yaml_model

CRITERION_ID_PATTERN = r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$"


class FrameworkCriterion(DomainModel):
    """One checkable requirement and the severity of failing it.

    `ai_risk_level` marks EU AI Act criteria that place a system in a risk
    class, such as the prohibited practices.
    """

    id: str = Field(pattern=CRITERION_ID_PATTERN, max_length=80)
    reference: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2_000)
    category: FindingCategory
    severity_if_unmet: Severity
    ai_risk_level: AIRiskLevel | None = None


class FrameworkPack(DomainModel):
    """All criteria for one framework, versioned with the code."""

    framework: Framework
    name: str = Field(min_length=1)
    version: str = Field(min_length=1, max_length=20)
    source_title: str = Field(min_length=1)
    source_url: HttpUrl
    criteria: tuple[FrameworkCriterion, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_criteria(self) -> Self:
        ids = [c.id for c in self.criteria]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate criterion ids: {duplicates}")
        if self.framework is not Framework.EU_AI_ACT and any(
            c.ai_risk_level is not None for c in self.criteria
        ):
            raise ValueError("only EU AI Act criteria can set ai_risk_level")
        return self


def load_framework_pack(framework: Framework, data_dir: Path = DEFAULT_DATA_DIR) -> FrameworkPack:
    """Load and validate `data/frameworks/<framework>.yaml`.

    Raises:
        PackLoadError: if the file is missing, invalid, or describes another framework.
    """
    path = data_dir / "frameworks" / f"{framework}.yaml"
    pack = load_yaml_model(path, FrameworkPack)
    if pack.framework is not framework:
        raise PackLoadError(f"{path}: describes {pack.framework}, expected {framework}")
    return pack
