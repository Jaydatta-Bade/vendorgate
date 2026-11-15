"""Checkpoint serialization limited to VendorGate's own state types.

LangGraph rebuilds classes named in a checkpoint. By default it accepts any
class with only a warning; an explicit allowlist means a tampered checkpoint
cannot make the orchestrator construct arbitrary objects on resume.
"""

from enum import StrEnum

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from vendorgate.domain import (
    AIGovernanceAssessment,
    Caller,
    Citation,
    ContractReview,
    Decision,
    FrameworkResult,
    LLMUsage,
    ParsedRequest,
    PolicyReview,
    ReviewDocuments,
    ReviewFinding,
    ReviewTask,
    RiskScore,
    VendorRequest,
    enums,
)
from vendorgate.orchestrator.state import StepFailure
from vendorgate.store import Pool

# Every closed vocabulary lives in `vendorgate.domain.enums` (ADR-0009).
_ENUM_TYPES = tuple(
    value
    for value in vars(enums).values()
    if isinstance(value, type) and issubclass(value, StrEnum) and value is not StrEnum
)

STATE_TYPES: tuple[type, ...] = (
    *_ENUM_TYPES,
    AIGovernanceAssessment,
    Caller,
    Citation,
    ContractReview,
    Decision,
    FrameworkResult,
    LLMUsage,
    ParsedRequest,
    PolicyReview,
    ReviewDocuments,
    ReviewFinding,
    ReviewTask,
    RiskScore,
    StepFailure,
    VendorRequest,
)


def checkpoint_serializer() -> JsonPlusSerializer:
    """Serializer for any checkpointer that stores review state."""
    return JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES)


def postgres_checkpointer(pool: Pool) -> AsyncPostgresSaver:
    """Checkpointer on the shared pool. Its tables come from `setup_checkpoint_tables`."""
    return AsyncPostgresSaver(conn=pool, serde=checkpoint_serializer())


async def setup_checkpoint_tables(conninfo: str) -> None:
    """Create or upgrade LangGraph's checkpoint tables. Idempotent.

    Run by `make migrate` after Alembic rather than at app start, so the app
    does not need DDL rights. It is not an Alembic revision because some of
    LangGraph's migrations use CREATE INDEX CONCURRENTLY, which cannot run
    inside Alembic's transaction.
    """
    async with AsyncPostgresSaver.from_conn_string(conninfo) as saver:
        await saver.setup()
