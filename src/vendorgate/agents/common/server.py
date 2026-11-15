"""Builds a specialist agent's HTTP app: agent card, JSON-RPC endpoint, health, auth."""

from dataclasses import dataclass

import structlog
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import (
    DefaultServerCallContextBuilder,
    add_a2a_routes_to_fastapi,
    create_agent_card_routes,
    create_jsonrpc_routes,
)
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    HTTPAuthSecurityScheme,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from fastapi import FastAPI, Request
from opentelemetry import trace
from starlette.types import ASGIApp, Receive, Scope, Send

from vendorgate.agents.common.executor import CALLER_STATE_KEY, ReviewExecutor
from vendorgate.api.problems import problem_response
from vendorgate.auth import DelegatedTokenVerifier, InvalidTokenError
from vendorgate.common.config import Settings
from vendorgate.common.telemetry import USER_ID, configure_telemetry, instrument_app

CARD_PATH = "/.well-known/agent-card.json"
RPC_PATH = "/"
JSON = "application/json"
_PUBLIC_PATHS = frozenset({CARD_PATH, "/healthz"})
_BEARER = "bearer"


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """What the agent card advertises."""

    name: str
    description: str
    skill_id: str
    skill_description: str
    url: str
    # OpenTelemetry service name, e.g. "vendorgate-contract".
    service: str
    version: str = "0.1.0"


def agent_card(spec: AgentSpec) -> AgentCard:
    """The public card: one skill, JSON in and out, bearer token required."""
    return AgentCard(
        name=spec.name,
        description=spec.description,
        version=spec.version,
        default_input_modes=[JSON],
        default_output_modes=[JSON],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[
            AgentInterface(protocol_binding="JSONRPC", url=spec.url, protocol_version="1.0")
        ],
        security_schemes={
            _BEARER: SecurityScheme(
                http_auth_security_scheme=HTTPAuthSecurityScheme(
                    scheme="bearer",
                    bearer_format="JWT",
                    description="Delegated token from the VendorGate orchestrator (ADR-0013)",
                )
            )
        },
        security_requirements=[SecurityRequirement(schemes={_BEARER: StringList()})],
        skills=[
            AgentSkill(
                id=spec.skill_id,
                name=spec.name,
                description=spec.skill_description,
                input_modes=[JSON],
                output_modes=[JSON],
                tags=["vendorgate", "review"],
            )
        ],
    )


class DelegatedAuthMiddleware:
    """Rejects calls without a valid delegated token; the card and health stay open.

    Binds the user to the log context, so the agent's logs name who it acts for.
    """

    def __init__(self, app: ASGIApp, *, verifier: DelegatedTokenVerifier) -> None:
        self.app = app
        self.verifier = verifier

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in _PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != _BEARER or not token:
            await self._reject(scope, receive, send, "a bearer token is required")
            return
        try:
            caller = self.verifier.verify(token)
        except InvalidTokenError as exc:
            await self._reject(scope, receive, send, str(exc))
            return
        scope.setdefault("state", {})[CALLER_STATE_KEY] = caller
        trace.get_current_span().set_attribute(USER_ID, caller.sub)
        with structlog.contextvars.bound_contextvars(user_id=caller.sub):
            await self.app(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send, detail: str) -> None:
        response = problem_response(
            401, detail=detail, instance=scope["path"], headers={"WWW-Authenticate": "Bearer"}
        )
        await response(scope, receive, send)


class _CallerContextBuilder(DefaultServerCallContextBuilder):
    """Hands the caller verified by the middleware to the executor."""

    def build(self, request: Request) -> ServerCallContext:
        context = super().build(request)
        context.state[CALLER_STATE_KEY] = request.scope.get("state", {}).get(CALLER_STATE_KEY)
        return context


def build_agent_app(
    spec: AgentSpec, executor: ReviewExecutor, verifier: DelegatedTokenVerifier, settings: Settings
) -> FastAPI:
    """An A2A server for one specialist, traced as `spec.service`."""
    configure_telemetry(settings, spec.service)
    card = agent_card(spec)
    handler = DefaultRequestHandler(
        agent_executor=executor, task_store=InMemoryTaskStore(), agent_card=card
    )
    app = FastAPI(title=spec.name, version=spec.version, docs_url=None, redoc_url=None)
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card, card_url=CARD_PATH),
        jsonrpc_routes=create_jsonrpc_routes(
            handler, RPC_PATH, context_builder=_CallerContextBuilder()
        ),
    )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(DelegatedAuthMiddleware, verifier=verifier)
    # Outermost, so the request span is current inside the auth middleware.
    instrument_app(app, settings)
    return app
