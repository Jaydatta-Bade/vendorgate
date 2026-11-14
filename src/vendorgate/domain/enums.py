"""Closed vocabularies used across the domain.

The scoring rules (ADR-0002) match on these values, so they are enums rather
than free text. Adding a member is a contract change: update the rules, the
agent prompts and the eval cases with it (ADR-0009).
"""

from enum import StrEnum


class RiskTier(StrEnum):
    """Overall outcome of the rules; `blocked` means the request cannot be approved as is."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    BLOCKED = "blocked"


class Severity(StrEnum):
    """Severity of a single finding."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Framework(StrEnum):
    """AI governance frameworks with a pack in `data/frameworks/`."""

    EU_AI_ACT = "eu_ai_act"
    NIST_AI_RMF = "nist_ai_rmf"
    ISO_42001 = "iso_42001"


class AIRiskLevel(StrEnum):
    """EU AI Act risk class of the vendor's AI system as it would be used here."""

    PROHIBITED = "prohibited"
    HIGH = "high"
    LIMITED = "limited"
    MINIMAL = "minimal"
    NOT_AI = "not_ai"


class ReviewKind(StrEnum):
    """Review that produced a finding.

    `intake` covers the orchestrator's own deterministic checks, such as the
    prompt-injection scan, which run before any specialist.
    """

    INTAKE = "intake"
    CONTRACT = "contract"
    POLICY = "policy"
    AI_GOVERNANCE = "ai_governance"


class CitationSource(StrEnum):
    """Kind of evidence a citation points at."""

    CONTRACT = "contract"
    SECURITY_SUMMARY = "security_summary"
    REQUEST = "request"
    POLICY = "policy"
    FRAMEWORK = "framework"


class DataCategory(StrEnum):
    """Data the requester expects the tool to process."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    PERSONAL = "personal"
    SENSITIVE_PERSONAL = "sensitive_personal"
    FINANCIAL = "financial"


class AffectedGroup(StrEnum):
    """People whose data or outcomes the tool would touch."""

    EMPLOYEES = "employees"
    JOB_CANDIDATES = "job_candidates"
    CUSTOMERS = "customers"
    GENERAL_PUBLIC = "general_public"


class Recommendation(StrEnum):
    """What the rules suggest to the approver. The human still decides."""

    APPROVE = "approve"
    REJECT = "reject"
    MANUAL_REVIEW = "manual_review"


class Role(StrEnum):
    """What an authenticated caller may do (ADR-0004).

    Requesters submit and read their own requests; approvers read and decide
    on others' requests; admins read everything but do not decide.
    """

    REQUESTER = "requester"
    APPROVER = "approver"
    ADMIN = "admin"


class DecisionOutcome(StrEnum):
    """What the human approver decided."""

    APPROVED = "approved"
    REJECTED = "rejected"


class FindingCategory(StrEnum):
    """What a finding is about. Grouped by the review that usually raises it."""

    # Contract terms
    DATA_RETENTION = "data_retention"
    DATA_OWNERSHIP = "data_ownership"
    TRAINING_ON_CUSTOMER_DATA = "training_on_customer_data"
    LIABILITY_CAP = "liability_cap"
    INDEMNITY = "indemnity"
    TERMINATION = "termination"
    AUTO_RENEWAL = "auto_renewal"
    SUB_PROCESSORS = "sub_processors"
    AUDIT_RIGHTS = "audit_rights"
    GOVERNING_LAW = "governing_law"

    # Company policy and security
    SECURITY_CERTIFICATION = "security_certification"
    DATA_RESIDENCY = "data_residency"
    ENCRYPTION = "encryption"
    ACCESS_CONTROL = "access_control"
    BREACH_NOTIFICATION = "breach_notification"
    PERSONAL_DATA_PROCESSING = "personal_data_processing"
    SPEND_APPROVAL = "spend_approval"

    # AI governance
    AI_RISK_CLASSIFICATION = "ai_risk_classification"
    AI_TRANSPARENCY = "ai_transparency"
    HUMAN_OVERSIGHT = "human_oversight"
    AI_RISK_MANAGEMENT = "ai_risk_management"
    AI_DATA_GOVERNANCE = "ai_data_governance"
    AI_ACCOUNTABILITY = "ai_accountability"
    AI_MONITORING = "ai_monitoring"
    AI_MANAGEMENT_SYSTEM = "ai_management_system"

    # Any review
    INJECTION_SUSPECTED = "injection_suspected"
    MISSING_INFORMATION = "missing_information"
