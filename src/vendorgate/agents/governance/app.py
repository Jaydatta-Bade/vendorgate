"""AI Governance agent server: `uvicorn vendorgate.agents.governance.app:create_app --factory`."""

from fastapi import FastAPI

from vendorgate.agents.common import AgentBudget, AgentSpec, ReviewExecutor, build_agent_app
from vendorgate.agents.governance.workflow import GovernanceReview
from vendorgate.auth import DelegatedTokenVerifier, agent_audience
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.logging import configure_logging
from vendorgate.domain import Framework, ReviewKind
from vendorgate.llm import StructuredLLM
from vendorgate.packs.frameworks import load_framework_pack
from vendorgate.prompts import load_prompt

PROMPT_COMPONENT = "ai_governance"


def create_app(settings: Settings | None = None, *, llm: StructuredLLM | None = None) -> FastAPI:
    """Build the agent. `llm` replaces the real model client, for tests."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    llm = llm or StructuredLLM.from_settings(settings)
    review = GovernanceReview(
        llm,
        {framework: load_framework_pack(framework) for framework in Framework},
        load_prompt(PROMPT_COMPONENT, settings.ai_governance_prompt_version),
    )
    executor = ReviewExecutor(
        review,
        model=llm.model,
        budget=lambda: AgentBudget(settings.agent_max_llm_calls, settings.agent_max_output_tokens),
        deadline_s=settings.agent_time_limit_s,
    )
    spec = AgentSpec(
        name="VendorGate AI Governance",
        description=(
            "Assesses a vendor tool's intended use against the EU AI Act, NIST AI RMF and "
            "ISO/IEC 42001 framework packs."
        ),
        skill_id="ai_governance_review",
        skill_description="Takes a ReviewTask; returns an AIGovernanceAssessment payload.",
        service="vendorgate-governance",
        url=str(settings.ai_governance_agent_url),
    )
    verifier = DelegatedTokenVerifier(
        settings.service_public_key_path.read_bytes(),
        audience=agent_audience(ReviewKind.AI_GOVERNANCE),
    )
    return build_agent_app(spec, executor, verifier, settings)
