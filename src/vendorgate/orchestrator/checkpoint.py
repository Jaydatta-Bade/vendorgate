"""Checkpoint serialization limited to VendorGate's own state types.

LangGraph rebuilds classes named in a checkpoint. By default it accepts any
class with only a warning; an explicit allowlist means a tampered checkpoint
cannot make the orchestrator construct arbitrary objects on resume.
"""

from enum import StrEnum

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from vendorgate.domain import (
    AIGovernanceAssessment,
    Citation,
    ContractReview,
    Decision,
    FrameworkResult,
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

# Every closed vocabulary lives in `vendorgate.domain.enums` (ADR-0009).
_ENUM_TYPES = tuple(
    value
    for value in vars(enums).values()
    if isinstance(value, type) and issubclass(value, StrEnum) and value is not StrEnum
)

STATE_TYPES: tuple[type, ...] = (
    *_ENUM_TYPES,
    AIGovernanceAssessment,
    Citation,
    ContractReview,
    Decision,
    FrameworkResult,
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
