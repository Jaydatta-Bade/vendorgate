"""Application settings loaded from the environment and an optional `.env` file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, HttpUrl, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

type AppEnv = Literal["dev", "test", "prod"]
type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
type Effort = Literal["low", "medium", "high", "xhigh", "max"]
type AgentMode = Literal["stub", "a2a", "disabled"]


class Settings(BaseSettings):
    """Runtime configuration. Every field maps to a `VENDORGATE_`-prefixed variable."""

    model_config = SettingsConfigDict(
        env_prefix="VENDORGATE_",
        env_file=".env",
        extra="ignore",
        frozen=True,
    )

    app_env: AppEnv = "dev"
    log_level: LogLevel = "INFO"
    log_json: bool = True

    # Kept secret because the DSN carries the database password.
    database_url: SecretStr
    mlflow_tracking_uri: HttpUrl = HttpUrl("http://localhost:5000")
    otel_exporter_otlp_endpoint: HttpUrl = HttpUrl("http://localhost:4317")

    # LLM access. The model has no default so a model name never lives in
    # code; only the orchestrator needs it, so tooling like migrations runs
    # without it. Without an API key the SDK falls back to its own credential
    # resolution (`ant auth login`). The key may use the standard
    # ANTHROPIC_API_KEY name, including in .env.
    llm_model: str | None = None
    llm_effort: Effort = "low"
    llm_max_tokens: int = Field(default=4_096, ge=256)
    llm_timeout_s: float = Field(default=60.0, gt=0)
    # The pydantic mypy plugin flags any AliasChoices as a dynamic alias,
    # even on an optional field like this one.
    anthropic_api_key: SecretStr | None = Field(  # type: ignore[pydantic-alias]
        None, validation_alias=AliasChoices("VENDORGATE_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    )
    parse_prompt_version: str = Field(default="v1", pattern=r"^v\d+$")

    review_timeout_s: float = Field(default=120.0, gt=0)
    max_concurrent_reviews: int = Field(default=4, ge=1)
    # Currency the procurement policy's spend thresholds are written in.
    policy_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")

    db_pool_min_size: int = Field(default=1, ge=1)
    db_pool_max_size: int = Field(default=10, ge=1)

    # API limits. A PDF's extracted text must also fit ReviewDocuments' limit.
    max_body_bytes: int = Field(default=10_000_000, ge=1_000)
    max_pdf_pages: int = Field(default=200, ge=1)
    events_poll_interval_s: float = Field(default=0.5, gt=0)
    events_max_duration_s: float = Field(default=900.0, gt=0)
    shutdown_grace_s: float = Field(default=20.0, ge=0)

    # Days after a decision before contract and security-summary text is purged.
    contract_retention_days: int = Field(default=90, ge=1)

    # Inbound caller tokens (ADR-0013). The defaults match `make dev-keys`.
    jwt_public_key_path: Path = Path(".dev/jwt_public.pem")
    jwt_issuer: str = "vendorgate-dev-issuer"
    jwt_audience: str = "vendorgate-api"
    jwt_leeway_s: float = Field(default=30.0, ge=0, le=300)
    # Key the orchestrator signs delegated agent tokens with.
    service_signing_key_path: Path = Path(".dev/service_private.pem")
    service_token_ttl_s: float = Field(default=300.0, gt=0, le=3_600)

    # Specialist agents (ADR-0014). Each review runs as `stub` (canned,
    # until its agent exists), `a2a`, or `disabled` (recorded as failed).
    contract_review_mode: AgentMode = "a2a"
    policy_review_mode: AgentMode = "a2a"
    ai_governance_review_mode: AgentMode = "a2a"
    contract_agent_url: HttpUrl = HttpUrl("http://127.0.0.1:8101")
    policy_agent_url: HttpUrl = HttpUrl("http://127.0.0.1:8102")
    ai_governance_agent_url: HttpUrl = HttpUrl("http://127.0.0.1:8103")
    a2a_retry_backoff_s: float = Field(default=0.5, ge=0)
    # Agents verify delegated tokens with the orchestrator's public key.
    service_public_key_path: Path = Path(".dev/service_public.pem")
    # Per review, inside each agent; keep the time limit below review_timeout_s.
    agent_time_limit_s: float = Field(default=90.0, gt=0)
    agent_max_llm_calls: int = Field(default=4, ge=1)
    agent_max_output_tokens: int = Field(default=16_000, ge=256)
    ai_governance_prompt_version: str = Field(default="v1", pattern=r"^v\d+$")
    contract_prompt_version: str = Field(default="v1", pattern=r"^v\d+$")
    # One review reads at most this many clauses; longer contracts go to a human.
    contract_max_clauses: int = Field(default=400, ge=1)
    policy_prompt_version: str = Field(default="v1", pattern=r"^v\d+$")
    policy_collection: str = Field(default="vendorgate-policies", min_length=1)
    policy_max_queries: int = Field(default=6, ge=1, le=10)
    policy_results_per_query: int = Field(default=5, ge=1, le=20)
    # Reranker score below which a passage is not used. Unrelated passages
    # score well under 0.05 on the sample policies; tuned with the evals.
    policy_min_relevance: float = 0.05

    # MCP tool servers used by the agents.
    clauselens_url: HttpUrl = HttpUrl("http://127.0.0.1:8110/mcp")
    anchorag_url: HttpUrl = HttpUrl("http://127.0.0.1:8120/mcp")
    mcp_timeout_s: float = Field(default=30.0, gt=0)
    # Contracts go to ClauseLens whole, so this sits above the document limit.
    mcp_max_argument_chars: int = Field(default=1_000_000, ge=1_000)

    # Per caller, per minute.
    submissions_per_minute: int = Field(default=10, ge=1)
    decisions_per_minute: int = Field(default=30, ge=1)

    @field_validator("database_url")
    @classmethod
    def _require_postgres_dsn(cls, value: SecretStr) -> SecretStr:
        PostgresDsn(value.get_secret_value())
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, read once on first use."""
    return Settings()
