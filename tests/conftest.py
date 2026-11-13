import os
from pathlib import Path

import pytest


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep a developer's .env and app shell variables out of a test."""
    monkeypatch.chdir(tmp_path)
    for name in [n for n in os.environ if n.startswith(("VENDORGATE_", "ANTHROPIC_"))]:
        monkeypatch.delenv(name)
