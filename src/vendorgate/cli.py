"""Operational commands: `vendorgate setup-checkpoints` and `vendorgate purge`."""

import argparse
import asyncio

from vendorgate.common.config import get_settings
from vendorgate.common.logging import configure_logging
from vendorgate.orchestrator.checkpoint import postgres_checkpointer, setup_checkpoint_tables
from vendorgate.retention import purge_expired_documents
from vendorgate.store import ReviewStore, open_pool


async def _purge() -> None:
    settings = get_settings()
    pool = await open_pool(settings.database_url.get_secret_value(), min_size=1, max_size=2)
    try:
        await purge_expired_documents(
            ReviewStore(pool),
            postgres_checkpointer(pool),
            retention_days=settings.contract_retention_days,
        )
    finally:
        await pool.close()


def main(argv: list[str] | None = None) -> None:
    """Entry point of the `vendorgate` command."""
    parser = argparse.ArgumentParser(prog="vendorgate")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-checkpoints", help="create or upgrade LangGraph's tables")
    commands.add_parser("purge", help="delete document text past the retention period")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    if args.command == "setup-checkpoints":
        asyncio.run(setup_checkpoint_tables(settings.database_url.get_secret_value()))
    else:
        asyncio.run(_purge())
