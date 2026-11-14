"""The one connection pool shared by the store and the LangGraph checkpointer."""

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

type Pool = AsyncConnectionPool[AsyncConnection[DictRow]]


async def open_pool(
    conninfo: str, *, min_size: int, max_size: int, timeout_s: float = 10.0
) -> Pool:
    """Open a pool and wait until its first connections are ready.

    The connection settings are the ones `AsyncPostgresSaver` requires:
    autocommit (it manages its own transactions), no server-side prepared
    statements, and rows as dicts. The store uses explicit transactions.
    """
    pool: Pool = AsyncConnectionPool(
        conninfo,
        connection_class=AsyncConnection[DictRow],
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        min_size=min_size,
        max_size=max_size,
        open=False,
    )
    await pool.open(wait=True, timeout=timeout_s)
    return pool
