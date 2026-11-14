"""Operational and development commands of the `vendorgate` executable."""

import argparse
import asyncio
import sys
from datetime import timedelta

from vendorgate.auth.devkeys import ISSUER_PRIVATE_KEY, dev_token, write_dev_keys
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.logging import configure_logging
from vendorgate.domain import Role
from vendorgate.orchestrator.checkpoint import postgres_checkpointer, setup_checkpoint_tables
from vendorgate.retention import purge_expired_documents
from vendorgate.store import ReviewStore, open_pool


async def _purge(settings: Settings) -> None:
    pool = await open_pool(settings.database_url.get_secret_value(), min_size=1, max_size=2)
    try:
        await purge_expired_documents(
            ReviewStore(pool),
            postgres_checkpointer(pool),
            retention_days=settings.contract_retention_days,
        )
    finally:
        await pool.close()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vendorgate")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-checkpoints", help="create or upgrade LangGraph's tables")
    commands.add_parser("purge", help="delete document text past the retention period")
    keys = commands.add_parser("dev-keys", help="create local signing keys in .dev/")
    keys.add_argument("--force", action="store_true", help="replace existing keys")
    token = commands.add_parser("dev-token", help="print a token signed by the dev issuer")
    token.add_argument("--sub", required=True, help="the user, e.g. lena@halden.example")
    token.add_argument(
        "--role", action="append", choices=[str(r) for r in Role], default=[], dest="roles"
    )
    token.add_argument("--minutes", type=int, default=60, help="lifetime (default 60)")
    return parser


def main(argv: list[str] | None = None) -> None:
    """Entry point of the `vendorgate` command."""
    args = _parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    key_dir = settings.jwt_public_key_path.parent
    match args.command:
        case "setup-checkpoints":
            asyncio.run(setup_checkpoint_tables(settings.database_url.get_secret_value()))
        case "purge":
            asyncio.run(_purge(settings))
        case "dev-keys":
            for path in write_dev_keys(key_dir, overwrite=args.force):
                sys.stdout.write(f"wrote {path}\n")
        case "dev-token":
            if settings.app_env == "prod":
                raise SystemExit("dev-token is disabled when VENDORGATE_APP_ENV=prod")
            token = dev_token(
                (key_dir / ISSUER_PRIVATE_KEY).read_bytes(),
                sub=args.sub,
                roles=[Role(r) for r in args.roles],
                issuer=settings.jwt_issuer,
                audience=settings.jwt_audience,
                ttl=timedelta(minutes=args.minutes),
            )
            sys.stdout.write(f"{token}\n")
