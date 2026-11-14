from collections.abc import Iterator

import pytest

from vendorgate.cli import main
from vendorgate.common.config import get_settings


@pytest.fixture
def cli_env(
    isolated_env: None, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", database_url)
    monkeypatch.setenv("VENDORGATE_LOG_JSON", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.usefixtures("cli_env")
@pytest.mark.parametrize("command", ["setup-checkpoints", "purge"])
def test_command_runs_against_the_database(command: str) -> None:
    main([command])


@pytest.mark.usefixtures("cli_env")
def test_unknown_command_exits_with_usage() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["drop-everything"])

    assert exit_info.value.code == 2
