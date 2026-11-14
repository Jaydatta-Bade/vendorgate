"""Application factory: `uvicorn vendorgate.api.app:create_app --factory`."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from vendorgate.api.limits import BodySizeLimitMiddleware
from vendorgate.api.problems import install_problem_handlers
from vendorgate.api.routes import health, requests
from vendorgate.api.services import Services
from vendorgate.auth import RateLimiter, ServiceTokenIssuer, TokenVerifier
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.logging import configure_logging, get_logger
from vendorgate.guardrails import PiiRedactor, PresidioRedactor
from vendorgate.orchestrator.checkpoint import postgres_checkpointer
from vendorgate.orchestrator.context import ReviewContext
from vendorgate.orchestrator.graph import build_graph
from vendorgate.orchestrator.parsing import AnthropicRequestParser, RequestParser
from vendorgate.orchestrator.specialists import SpecialistClient, StubSpecialistClient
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
) -> FastAPI:
    """Build the orchestrator API.

    The keyword arguments replace the real clients, for tests. Without
    `specialists`, reviews use the stub client until the A2A agents exist
    (Phase 5), and the app logs a warning saying so.
    """
    settings = settings or get_settings()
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
        try:
            if specialists is None:
                log.warning("specialist_agents_not_connected", using="StubSpecialistClient")
            store = ReviewStore(pool)
            graph = build_graph(postgres_checkpointer(pool))
            context = ReviewContext(
                parser=parser or AnthropicRequestParser.from_settings(settings),
                specialists=specialists or StubSpecialistClient(),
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
            )
            await worker.recover()
            yield
            await worker.aclose(settings.shutdown_grace_s)
        finally:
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
    return app


def _read_key(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(f"key file {path} not found; run `make dev-keys`") from None
