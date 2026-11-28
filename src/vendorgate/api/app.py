"""Application factory: `uvicorn vendorgate.api.app:create_app --factory`."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI

from vendorgate.api.limits import BodySizeLimitMiddleware
from vendorgate.api.problems import install_problem_handlers
from vendorgate.api.routes import health, requests
from vendorgate.api.services import Services
from vendorgate.api.web import mount_web
from vendorgate.auth import RateLimiter, ServiceTokenIssuer, TokenVerifier
from vendorgate.common.config import AgentMode, Settings, get_settings
from vendorgate.common.logging import configure_logging, get_logger
from vendorgate.common.telemetry import configure_telemetry, instrument_app
from vendorgate.domain import ReviewKind
from vendorgate.guardrails import PiiRedactor, PresidioRedactor
from vendorgate.ingest import DocumentFetcher
from vendorgate.orchestrator.a2a_client import A2ASpecialistClient
from vendorgate.orchestrator.checkpoint import postgres_checkpointer
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import build_graph
from vendorgate.orchestrator.mlflow_log import MlflowReviewLog, ReviewRunLog
from vendorgate.orchestrator.parsing import AnthropicRequestParser, RequestParser
from vendorgate.orchestrator.specialists import (
    DisabledSpecialistClient,
    RoutingSpecialistClient,
    SpecialistClient,
    StubSpecialistClient,
)
from vendorgate.orchestrator.worker import ReviewWorker
from vendorgate.store import ReviewStore, open_pool

log = get_logger(__name__)

_MINUTE = 60.0


def create_app(
    settings: Settings | None = None,
    *,
    parser: RequestParser | None = None,
    specialists: SpecialistClient | None = None,
    redactor: PiiRedactor | None = None,
    run_log: ReviewRunLog | None = None,
    fetcher: DocumentFetcher | None = None,
) -> FastAPI:
    """Build the orchestrator API.

    The keyword arguments replace the real clients, for tests. Without
    `specialists`, each review goes where its `*_review_mode` setting says:
    a stub, its A2A agent, or nowhere (disabled). Without `run_log`, reviews
    are logged to MLflow when `mlflow_enabled` is set.
    """
    settings = settings or get_settings()
    configure_telemetry(settings, "vendorgate-orchestrator")
    if run_log is None and settings.mlflow_enabled:
        run_log = MlflowReviewLog.from_settings(settings)
    # Fail at start-up, not on the first request, when a key is missing.
    verifier = TokenVerifier(
        _read_key(settings.jwt_public_key_path),
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        leeway_s=settings.jwt_leeway_s,
    )
    agent_tokens = ServiceTokenIssuer(
        _read_key(settings.service_signing_key_path), ttl_s=settings.service_token_ttl_s
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, json=settings.log_json)
        pool = await open_pool(
            settings.database_url.get_secret_value(),
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
        )
        http = httpx.AsyncClient()
        try:
            store = ReviewStore(pool)
            graph = build_graph(postgres_checkpointer(pool))
            context = ReviewContext(
                parser=parser or AnthropicRequestParser.from_settings(settings),
                specialists=specialists or _specialists(settings, http),
                recorder=store,
                agent_tokens=agent_tokens,
                review_timeout_s=settings.review_timeout_s,
                policy_currency=settings.policy_currency,
                versions={
                    "llm_model": settings.llm_model or "unset",
                    "parse_prompt": settings.parse_prompt_version,
                },
            )
            # Loading the spaCy model takes a moment; keep it off the loop.
            pii: PiiRedactor = (
                redactor if redactor is not None else await asyncio.to_thread(PresidioRedactor)
            )
            worker = ReviewWorker(
                graph,
                store,
                context,
                pii,
                max_concurrent_reviews=settings.max_concurrent_reviews,
                prices=settings.llm_prices,
                run_log=run_log,
            )
            app.state.services = Services(
                settings=settings,
                pool=pool,
                store=store,
                graph=graph,
                worker=worker,
                verifier=verifier,
                submission_limit=RateLimiter(settings.submissions_per_minute, _MINUTE),
                decision_limit=RateLimiter(settings.decisions_per_minute, _MINUTE),
                fetcher=fetcher
                or DocumentFetcher(
                    timeout_s=settings.url_fetch_timeout_s,
                    max_bytes=settings.max_body_bytes,
                    max_redirects=settings.url_fetch_max_redirects,
                ),
            )
            await worker.recover()
            yield
            await worker.aclose(settings.shutdown_grace_s)
        finally:
            await http.aclose()
            await pool.close()

    # Interactive docs only outside production.
    docs = settings.app_env != "prod"
    app = FastAPI(
        title="VendorGate orchestrator",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    install_problem_handlers(app)
    app.include_router(health.router)
    app.include_router(requests.router)
    mount_web(app, settings.web_dir)
    instrument_app(app, settings)
    return app


def _read_key(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(f"key file {path} not found; run `make dev-keys`") from None


def _specialists(settings: Settings, http: httpx.AsyncClient) -> SpecialistClient:
    """Route each review kind by its `*_review_mode` setting."""
    urls = {
        ReviewKind.CONTRACT: settings.contract_agent_url,
        ReviewKind.POLICY: settings.policy_agent_url,
        ReviewKind.AI_GOVERNANCE: settings.ai_governance_agent_url,
    }
    modes = {
        ReviewKind.CONTRACT: settings.contract_review_mode,
        ReviewKind.POLICY: settings.policy_review_mode,
        ReviewKind.AI_GOVERNANCE: settings.ai_governance_review_mode,
    }
    clients: dict[AgentMode, SpecialistClient] = {
        "stub": StubSpecialistClient(),
        "a2a": A2ASpecialistClient(
            {kind: str(url) for kind, url in urls.items()},
            http,
            # Per attempt: the agent's own limit plus network slack.
            timeout_s=settings.agent_time_limit_s + 5,
            backoff_s=settings.a2a_retry_backoff_s,
        ),
        "disabled": DisabledSpecialistClient(),
    }
    stubbed = sorted(str(kind) for kind, mode in modes.items() if mode == "stub")
    if stubbed:
        log.warning("specialist_reviews_stubbed", reviews=stubbed)
    return RoutingSpecialistClient({kind: clients[mode] for kind, mode in modes.items()})
