"""Contract Risk agent server: `uvicorn vendorgate.agents.contract.app:create_app --factory`."""

import httpx2
from fastapi import FastAPI

from vendorgate.agents.common import AgentBudget, AgentSpec, ReviewExecutor, build_agent_app
from vendorgate.agents.common.mcp import MCPToolClient
from vendorgate.agents.contract.clauselens import ALLOWED_TOOLS, ClauseLens
from vendorgate.agents.contract.workflow import ContractReview
from vendorgate.auth import DelegatedTokenVerifier, agent_audience
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.logging import configure_logging
from vendorgate.domain import ReviewKind
from vendorgate.llm import StructuredLLM
from vendorgate.prompts import load_prompt

PROMPT_COMPONENT = "contract_review"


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
    clauselens = ClauseLens(
        MCPToolClient(
            str(settings.clauselens_url),
            allowed_tools=ALLOWED_TOOLS,
            timeout_s=settings.mcp_timeout_s,
            max_argument_chars=settings.mcp_max_argument_chars,
            transport=mcp_transport,
        )
    )
    review = ContractReview(
        llm,
        clauselens,
        load_prompt(PROMPT_COMPONENT, settings.contract_prompt_version),
        max_clauses=settings.contract_max_clauses,
    )
    executor = ReviewExecutor(
        review,
        model=llm.model,
        budget=lambda: AgentBudget(settings.agent_max_llm_calls, settings.agent_max_output_tokens),
        deadline_s=settings.agent_time_limit_s,
    )
    spec = AgentSpec(
        name="VendorGate Contract Risk",
        description=(
            "Finds clauses in a vendor contract that put the buyer at risk; every quote is "
            "verified verbatim with ClauseLens."
        ),
        skill_id="contract_review",
        skill_description="Takes a ReviewTask; returns {findings: [...]} with verified quotes.",
        service="vendorgate-contract",
        url=str(settings.contract_agent_url),
    )
    verifier = DelegatedTokenVerifier(
        settings.service_public_key_path.read_bytes(), audience=agent_audience(ReviewKind.CONTRACT)
    )
    return build_agent_app(spec, executor, verifier, settings)
