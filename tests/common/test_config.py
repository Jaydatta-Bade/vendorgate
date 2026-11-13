from pathlib import Path

import pytest
from pydantic import ValidationError

from vendorgate.common.config import Settings, get_settings

DSN = "postgresql://vendorgate:s3cret@localhost:5432/vendorgate"


pytestmark = pytest.mark.usefixtures("isolated_env")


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


def test_llm_defaults_to_low_effort_and_no_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)

    settings = Settings()

    assert settings.llm_model is None
    assert settings.llm_effort == "low"
    assert settings.policy_currency == "EUR"


def test_rejects_unknown_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)
    monkeypatch.setenv("VENDORGATE_LLM_EFFORT", "extreme")

    with pytest.raises(ValidationError, match="llm_effort"):
        Settings()


@pytest.mark.parametrize("name", ["VENDORGATE_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"])
def test_reads_anthropic_key_under_either_name(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", DSN)
    monkeypatch.setenv(name, "test-key")

    key = Settings().anthropic_api_key

    assert key is not None
    assert key.get_secret_value() == "test-key"
