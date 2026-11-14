from collections.abc import Iterator

import pytest

from vendorgate.auth import TokenVerifier
from vendorgate.cli import main
from vendorgate.common.config import get_settings
from vendorgate.domain import Caller, Role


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


def test_dev_keys_then_dev_token_prints_a_verifiable_token(
    isolated_env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VENDORGATE_DATABASE_URL", "postgresql://unused@localhost/unused")
    get_settings.cache_clear()
    try:
        main(["dev-keys"])
        capsys.readouterr()
        main(["dev-token", "--sub", "lena@halden.example", "--role", "approver"])
        token = capsys.readouterr().out.strip()
        settings = get_settings()
        verifier = TokenVerifier(
            settings.jwt_public_key_path.read_bytes(),
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            leeway_s=0,
        )

        assert verifier.verify(token) == Caller(
            sub="lena@halden.example", roles=frozenset({Role.APPROVER})
        )
        monkeypatch.setenv("VENDORGATE_APP_ENV", "prod")
        get_settings.cache_clear()
        with pytest.raises(SystemExit, match="disabled"):
            main(["dev-token", "--sub", "lena@halden.example"])
    finally:
        get_settings.cache_clear()
