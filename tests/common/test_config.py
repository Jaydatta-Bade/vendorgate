from pathlib import Path

import pytest
from pydantic import ValidationError

from vendorgate.common.config import Settings, get_settings

DSN = "postgresql://vendorgate:s3cret@localhost:5432/vendorgate"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep a developer's .env and shell variables out of these tests."""
    monkeypatch.chdir(tmp_path)
    for name in (
        "VENDORGATE_APP_ENV",
        "VENDORGATE_LOG_LEVEL",
        "VENDORGATE_LOG_JSON",
        "VENDORGATE_DATABASE_URL",
        "VENDORGATE_MLFLOW_TRACKING_URI",
        "VENDORGATE_OTEL_EXPORTER_OTLP_ENDPOINT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_defaults_apply_when_only_database_url_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)

    settings = Settings()

    assert settings.app_env == "dev"
    assert settings.log_level == "INFO"
    assert settings.log_json is True
    assert str(settings.mlflow_tracking_uri) == "http://localhost:5000/"


def test_environment_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)
    monkeypatch.setenv("VENDORGATE_APP_ENV", "prod")
    monkeypatch.setenv("VENDORGATE_LOG_JSON", "false")

    settings = Settings()

    assert settings.app_env == "prod"
    assert settings.log_json is False


def test_reads_dotenv_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"VENDORGATE_DATABASE_URL={DSN}\nVENDORGATE_LOG_LEVEL=DEBUG\n")

    settings = Settings()

    assert settings.log_level == "DEBUG"


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings()


def test_rejects_non_postgres_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", "mysql://user:pw@localhost/db")

    with pytest.raises(ValidationError):
        Settings()


def test_rejects_unknown_log_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)
    monkeypatch.setenv("VENDORGATE_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError, match="log_level"):
        Settings()


def test_database_password_is_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)

    assert "s3cret" not in repr(Settings())


def test_get_settings_reads_environment_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)
    get_settings.cache_clear()
    try:
        first = get_settings()
        monkeypatch.setenv("VENDORGATE_APP_ENV", "prod")

        assert get_settings() is first
        assert first.app_env == "dev"
    finally:
        get_settings.cache_clear()
