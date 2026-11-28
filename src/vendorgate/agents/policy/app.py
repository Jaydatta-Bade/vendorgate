"""Policy & Security agent server: `uvicorn vendorgate.agents.policy.app:create_app --factory`."""

import httpx2
from fastapi import FastAPI

from vendorgate.agents.common import AgentBudget, AgentSpec, ReviewExecutor, build_agent_app
from vendorgate.agents.common.mcp import MCPToolClient
from vendorgate.agents.policy.anchorag import ALLOWED_TOOLS, AnchorAG
from vendorgate.agents.policy.workflow import PolicyReview
from vendorgate.auth import DelegatedTokenVerifier, agent_audience
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.logging import configure_logging
from vendorgate.domain import ReviewKind
from vendorgate.llm import StructuredLLM
from vendorgate.prompts import load_prompt

PROMPT_COMPONENT = "policy_review"


def create_app(
    settings: Settings | None = None,
    *,
    llm: StructuredLLM | None = None,
    mcp_transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the agent. `llm` and `mcp_transport` replace the real clients, for tests."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    llm = llm or StructuredLLM.from_settings(settings)
    anchorag = AnchorAG(
        MCPToolClient(
            str(settings.anchorag_url),
            allowed_tools=ALLOWED_TOOLS,
            timeout_s=settings.policy_search_timeout_s,
            max_argument_chars=settings.mcp_max_argument_chars,
            transport=mcp_transport,
        ),
        collection=settings.policy_collection,
        max_concurrent=settings.policy_search_concurrency,
    )
    review = PolicyReview(
        llm,
        anchorag,
        load_prompt(PROMPT_COMPONENT, settings.policy_prompt_version),
        max_queries=settings.policy_max_queries,
        results_per_query=settings.policy_results_per_query,
        min_relevance=settings.policy_min_relevance,
    )
    executor = ReviewExecutor(
        review,
        model=llm.model,
        budget=lambda: AgentBudget(settings.agent_max_llm_calls, settings.agent_max_output_tokens),
        deadline_s=settings.agent_time_limit_s,
    )
    spec = AgentSpec(
        name="VendorGate Policy & Security",
        description=(
            "Checks a vendor request against company policy, retrieved from AnchorAG; every "
            "finding quotes the policy passage it rests on."
        ),
        skill_id="policy_review",
        skill_description="Takes a ReviewTask; returns {findings: [...]} citing policy passages.",
        service="vendorgate-policy",
        url=str(settings.policy_agent_url),
    )
    verifier = DelegatedTokenVerifier(
        settings.service_public_key_path.read_bytes(), audience=agent_audience(ReviewKind.POLICY)
    )
    return build_agent_app(spec, executor, verifier, settings)
