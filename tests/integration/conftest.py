"""A throwaway Postgres, migrated like `make migrate`, and helpers to run the API on it.

Needs Docker. Tests never clean up: every request gets a fresh id, and the
audit log could not be truncated anyway.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from alembic import command
from alembic.config import Config
from testcontainers.community.postgres import PostgresContainer

from tests.orchestrator.conftest import FakeParser, IdentityRedactor, RecordingSpecialists
from vendorgate.api.app import create_app
from vendorgate.common.config import Settings, get_settings
from vendorgate.orchestrator.checkpoint import setup_checkpoint_tables
from vendorgate.packs import load_vendor_pack
from vendorgate.store import Pool, open_pool

# Same image as docker-compose.yml.
POSTGRES_IMAGE = "pgvector/pgvector:0.8.7-pg16-trixie"
REPO_ROOT = Path(__file__).parents[2]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.is_relative_to(Path(__file__).parent):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with PostgresContainer(POSTGRES_IMAGE, driver=None) as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        yield url


def _migrate(url: str) -> None:
    previous = os.environ.get("VENDORGATE_DATABASE_URL")
    os.environ["VENDORGATE_DATABASE_URL"] = url
    get_settings.cache_clear()
    try:
        command.upgrade(Config(REPO_ROOT / "alembic.ini"), "head")
    finally:
        if previous is None:
            del os.environ["VENDORGATE_DATABASE_URL"]
        else:
            os.environ["VENDORGATE_DATABASE_URL"] = previous
        get_settings.cache_clear()
    asyncio.run(setup_checkpoint_tables(url))


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        database_url=database_url,  # type: ignore[arg-type]
        log_json=False,
        events_poll_interval_s=0.02,
        shutdown_grace_s=0.2,
        max_body_bytes=200_000,
    )


@pytest.fixture
async def pool(settings: Settings) -> AsyncIterator[Pool]:
    pool = await open_pool(settings.database_url.get_secret_value(), min_size=1, max_size=4)
    yield pool
    await pool.close()


@asynccontextmanager
async def running_api(settings: Settings, **overrides: Any) -> AsyncIterator[httpx.AsyncClient]:
    """Start the app's lifespan and talk to it in-process; stopping it is a restart."""
    app = create_app(
        settings,
        parser=overrides.get("parser", FakeParser()),
        specialists=overrides.get("specialists", RecordingSpecialists()),
        redactor=overrides.get("redactor", IdentityRedactor()),
    )
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


def submission(pack: str = "tallyboard", **request_overrides: Any) -> dict[str, Any]:
    """JSON body for `POST /v1/requests` from a sample vendor pack."""
    loaded = load_vendor_pack(pack)
    request = loaded.request.model_dump(mode="json", exclude={"request_id", "submitted_at"})
    return {
        "request": request | request_overrides,
        "documents": loaded.documents.model_dump(mode="json"),
    }


async def wait_for_status(
    client: httpx.AsyncClient, request_id: UUID | str, status: str, timeout_s: float = 10.0
) -> dict[str, Any]:
    """Poll `GET /v1/requests/{id}` until the status is reached."""
    async with asyncio.timeout(timeout_s):
        while True:
            response = await client.get(f"/v1/requests/{request_id}")
            body: dict[str, Any] = response.json()
            if body["status"] == status:
                return body
            await asyncio.sleep(0.02)


APPROVAL = {"outcome": "approved", "approver": "lena.approver@halden.example"}
