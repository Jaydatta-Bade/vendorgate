# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Repository foundation: uv project on Python 3.14, ruff, mypy strict,
  pytest, pre-commit with gitleaks, and CI with `pip-audit`.
- Settings (`vendorgate.common.config`) and structured JSON logging with
  request ids and secret redaction (`vendorgate.common.logging`).
- Docker Compose infrastructure: Postgres 16 with pgvector, MLflow,
  OpenTelemetry collector and Jaeger.
- ADR-0005 to ADR-0008: Python 3.14, AI Governance agent, guardrails and
  security baseline, MCP for tools and A2A for agents.
