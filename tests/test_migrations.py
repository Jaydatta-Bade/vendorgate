"""Migration chain checks that need no database: offline SQL generation only."""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from vendorgate.common.config import get_settings

MIGRATIONS_DIR = Path(__file__).parents[1] / "migrations"


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Iterator[Config]:
    # No ini file, so env.py leaves the test process's logging config alone.
    monkeypatch.setenv(
        "VENDORGATE_DATABASE_URL", "postgresql://vendorgate:unused@localhost:5432/vendorgate"
    )
    get_settings.cache_clear()
    config = Config(output_buffer=io.StringIO())
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    yield config
    get_settings.cache_clear()


def test_history_is_linear_with_a_single_head(alembic_config: Config) -> None:
    script = ScriptDirectory.from_config(alembic_config)

    assert len(script.get_heads()) == 1
    assert len(script.get_bases()) == 1


def test_upgrade_and_downgrade_render_as_sql(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head", sql=True)
    command.downgrade(alembic_config, "head:base", sql=True)

    output = alembic_config.output_buffer
    assert isinstance(output, io.StringIO)
    sql = output.getvalue()
    assert "CREATE TABLE alembic_version" in sql
    assert "DELETE FROM alembic_version" in sql
