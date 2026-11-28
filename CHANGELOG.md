# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Web UI (ADR-0020, `web/`, `make web`): React + TypeScript built by Vite and
  served by the API at `/`. Submit a request (text, file or link, or one of
  the ten sample vendors), watch the three reviewers run, read cited
  findings, approve or reject. `'self'`-only Content-Security-Policy; tokens
  stay in session storage and headers.
- Documents by URL (ADR-0019): `contract_url` and `security_summary_url` on
  `POST /v1/requests/upload`, fetched over https from public addresses only,
  re-checked on every redirect, with the connection pinned to the checked
  address, a size cap and one deadline.
- `make demo` prepares a first review in one step; `docs/RUNBOOK.md`,
  `docs/governance/system.md`, `docs/adr/README.md` and a demo GIF.
- CI type-checks, tests and builds the UI and audits its npm dependencies;
  Dependabot covers npm.

- Evals (ADR-0017, `evals/`, `make evals`): 30 golden cases, 10 attack
  cases and 20 retrieval queries; deterministic scorers and an LLM judge run
  through MLflow's GenAI evaluation harness; per-run and total spending
  caps; results in `docs/EVAL_RESULTS.md`.
- v2 prompts for the Contract, Policy and AI Governance agents, written
  from the v1 eval failures, now the default (tier within the acceptable
  range 82% → 95% on the golden set).

- Observability (ADR-0016, `docs/OBSERVABILITY.md`): one OpenTelemetry trace
  per review across the orchestrator, agents, LLM and MCP calls, with
  `user.id` on spans and `trace_id`/`span_id` in every log line; per-step LLM
  usage reported by the agents and priced from `VENDORGATE_LLM_PRICES`;
  review, agent, token and cost metrics; Prometheus with SLO alert rules;
  one MLflow run per review. Graph version 3 (adds `usage`); versions 1 and
  2 still resume at approval.
- Test that PDF parsing and PII redaction stay off the event loop.

- Policy & Security agent over A2A (`vendorgate.agents.policy`, port 8102):
  planned searches over AnchorAG's MCP `search`, a relevance floor, one
  follow-up round for uncovered topics, and quotes checked against the cited
  policy passage (ADR-0015). `policy_review_mode` now defaults to `a2a`.
- `make ingest-policies` loads `data/policies/` into AnchorAG; `make run`
  starts AnchorAG if it is not up (as a container since ADR-0021).

- Contract Risk agent over A2A (`vendorgate.agents.contract`, port 8101):
  ClauseLens segments the contract, one LLM call names risky clauses, and
  every quote is verified verbatim before it becomes a finding.
- MCP tool client for agents with a tool allowlist, argument size limit and
  timeout (`vendorgate.agents.common.mcp`).
- ClauseLens container built from the sibling checkout; `make run` starts it.

- AI Governance agent served over A2A (`vendorgate.agents.governance`,
  port 8103): one structured LLM call, findings built from the framework
  packs, risk class never below a flagged classification criterion.
- Shared agent runtime (`vendorgate.agents.common`): agent card, JSON-RPC
  endpoint, delegated-token check, budgets and deadlines (ADR-0014).
- A2A specialist client with one retry on transient errors, and per-review
  modes (`stub`, `a2a`, `disabled`).
- Dockerfile (multi-stage uv, non-root), Compose `app` profile, and a CI job
  that scans the image with Trivy and publishes a CycloneDX SBOM.
- `make run` now starts the orchestrator and the agents.

- Authentication and authorization (`vendorgate.auth`, ADR-0013): RS256
  caller JWTs on every `/v1` route; requester and approver taken from the
  token; approvers cannot decide on their own requests; reads limited to the
  requester, approvers and admins; per-caller rate limits; delegated
  per-agent tokens on specialist calls.
- `make dev-keys` and `make dev-token` for a local identity issuer.

### Changed

- Rules version 2 (ADR-0018): a `high` tier recommends a full manual review
  instead of approval. Eval labels updated to match.
- The Policy agent caps AnchorAG searches in flight
  (`VENDORGATE_POLICY_SEARCH_CONCURRENCY`, default 4) and times a search
  only once it has a slot (`VENDORGATE_POLICY_SEARCH_TIMEOUT_S`, 60 s), so
  searches no longer time out when several reviews run at once.
- AnchorAG runs as a Compose service built from `../anchorag` with small CPU
  models (bge-small-en-v1.5, MiniLM-L6 reranker), its index in an
  `anchorag` database on VendorGate's Postgres (ADR-0021). `make run` and
  `make ingest-policies` use it, and the `app` profile now runs the Policy
  agent. Retrieval recall@5 went from 0.95 to 1.00 on the 20-query eval;
  model downloads from about 4.5GB to 220MB.
- Coverage gate raised from 80% to 85%.

- API bodies no longer carry `requester` or `approver`.
- Idempotency keys are unique per requester (migration 0003).
- Graph version 2 stores the submitting caller in state; version-1 runs
  paused at approval still resume.

- Orchestrator API (`vendorgate.api`) under `/v1`: submit (JSON or PDF/text
  upload) with `Idempotency-Key`, read, decide, and progress as Server-Sent
  Events; RFC 9457 errors, body size limit, `/healthz` and `/readyz`.
- Durable reviews: Postgres checkpointer on a shared pool, background
  `ReviewWorker` with restart recovery and graceful shutdown, and a guarded
  request status so concurrent decisions get 409 (ADR-0012).
- `requests`, `decisions` and append-only `audit_events` tables (migration
  0002); `act` writes the decision and audit row in one transaction.
- Graph version check before resuming a paused review (ADR-0011).
- Retention purge (`make purge`) and `vendorgate` CLI; `make migrate` also
  creates the checkpoint tables; `make run` starts the API.
- Integration tests on a throwaway Postgres via testcontainers.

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
