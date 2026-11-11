"""Application settings loaded from the environment and an optional `.env` file."""

from functools import lru_cache
from typing import Literal

from pydantic import HttpUrl, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

type AppEnv = Literal["dev", "test", "prod"]
type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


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

    @field_validator("database_url")
    @classmethod
    def _require_postgres_dsn(cls, value: SecretStr) -> SecretStr:
        PostgresDsn(value.get_secret_value())
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, read once on first use."""
    return Settings()
