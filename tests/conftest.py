import os
from pathlib import Path

import pytest

from vendorgate.auth.devkeys import write_dev_keys


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep a developer's .env and app shell variables out of a test."""
    monkeypatch.chdir(tmp_path)
    for name in [n for n in os.environ if n.startswith(("VENDORGATE_", "ANTHROPIC_"))]:
        monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def key_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Dev issuer and service key pairs, made once per test session."""
    directory = tmp_path_factory.mktemp("keys")
    write_dev_keys(directory)
    return directory
