# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- LangGraph orchestrator (`vendorgate.orchestrator`): intake, structured
  request parsing, parallel review fan-out with `Send`, aggregation,
  deterministic scoring with a recommendation, and a human approval
  `interrupt()` with resume. Specialists are stubs until Phase 5.
- Guardrails (`vendorgate.guardrails`): Presidio PII redaction, prompt
  injection heuristic, untrusted-text fencing, and specialist output
  validation that drops and counts uncited findings.
- Anthropic SDK request parser with versioned prompts (ADR-0010).
- Checkpoint serializer restricted to VendorGate state types.
- 80% coverage gate in `make check`.

- Domain models (`vendorgate.domain`): vendor request (cost with an explicit
  ISO 4217 currency), cited review findings,
  the three specialist review results, risk score and decision, with closed
  enums for categories, severities, tiers and frameworks (ADR-0009).
- Data packs (`vendorgate.packs`, `data/`): EU AI Act, NIST AI RMF and
  ISO/IEC 42001 criteria, four fictional company policies and ten fictional
  vendor packs, including an adversarial one with prompt-injection text.
- Alembic with an empty baseline migration and `make migrate`.
- Repository foundation: uv project on Python 3.14, ruff, mypy strict,
  pytest, pre-commit with gitleaks, and CI with `pip-audit`.
- Settings (`vendorgate.common.config`) and structured JSON logging with
  request ids and secret redaction (`vendorgate.common.logging`).
- Docker Compose infrastructure: Postgres 16 with pgvector, MLflow,
  OpenTelemetry collector and Jaeger.
- ADR-0005 to ADR-0008: Python 3.14, AI Governance agent, guardrails and
  security baseline, MCP for tools and A2A for agents.
