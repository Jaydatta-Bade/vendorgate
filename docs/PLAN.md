# Build Plan

Work top to bottom. One phase per session (or a few). Each phase ends with a
working, tested, committed system — never leave the repo half-built.

Status legend: `[ ]` todo · `[x]` done

---

## Phase 0 — Repo foundation

Goal: an empty but professional repo that CI can verify.

- [x] `pyproject.toml` with uv, Python 3.14 (ADR-0005), src layout (`src/vendorgate/`)
- [x] ruff (lint + format, incl. bandit `S` rules), mypy strict, pytest + pytest-asyncio (auto mode), coverage report
- [x] `.pre-commit-config.yaml` (ruff, ruff-format, mypy, gitleaks, end-of-file, trailing whitespace)
- [x] `Makefile` with targets listed in `CLAUDE.md`
- [x] `docker-compose.yml`: postgres 16 + pgvector, MLflow server (Postgres-backed), OTel collector, Jaeger
- [x] `vendorgate/common/config.py` — pydantic-settings, `.env.example`
- [x] `vendorgate/common/logging.py` — structured JSON logging with request id and secret redaction
- [x] GitHub Actions: lint + typecheck + test + `pip-audit` on push/PR; actions pinned by SHA; Dependabot
- [x] `LICENSE`, `SECURITY.md`, `CHANGELOG.md`
- [x] ADRs 0005–0008 (Python 3.14, AI Governance agent, guardrails, MCP vs A2A)
- [x] One smoke test that imports the package

**Done when:** `make check` passes locally and in CI; `make up` starts all infra.

---

## Phase 1 — Domain models and sample data

Goal: the shapes everything else depends on.

- [x] `vendorgate/domain/` Pydantic models: `VendorRequest`, `ReviewFinding`,
      `ContractReview`, `PolicyReview`, `AIGovernanceAssessment`,
      `FrameworkResult`, `RiskScore`, `Decision`
- [x] Enums: `RiskTier` (low/medium/high/blocked), `Framework`
      (eu_ai_act/nist_ai_rmf/iso_42001), `AIRiskLevel`
      (prohibited/high/limited/minimal/not_ai)
- [x] `data/vendors/` — 10 fictional vendor packs (request + contract text +
      security summary). Fictional company names only.
- [x] `data/policies/` — fictional company procurement, security and data
      protection policy docs (markdown)
- [x] `data/frameworks/` — EU AI Act, NIST AI RMF and ISO/IEC 42001 packs
      (criteria, references, severity mapping; summarized, not reproduced)
- [x] Alembic set up with an empty baseline migration (`make migrate`)
- [x] Model tests: validation, serialization round-trips, packs load and validate
- [x] ADR-0009: closed finding taxonomy and mandatory citations

**Done when:** models are typed, tested, and sample data loads cleanly.

---

## Phase 2 — Orchestrator graph with stubbed agents

Goal: the full LangGraph spine works end to end with fake specialists.

- [x] `orchestrator/state.py` — typed state with a `graph_version`; each
      review branch writes its own key, and `failures` / `dropped_findings`
      use reducers so parallel branches merge correctly
- [x] Nodes: `intake` (injection scan) → `parse_request` (single structured
      LLM call) → fan-out with `Send` to 3 review nodes → `aggregate` →
      `score` (deterministic) → `approval` (`interrupt()`) → `act`
- [x] Routing as data (ADR-0010): `score` sets a recommendation — reject for
      blocked, manual review for failures, injection or another currency,
      approve otherwise — and every path goes to a human
- [x] `orchestrator/rules.py` — pure-function risk scoring, 100% branch coverage
- [x] Review nodes call a `SpecialistClient` protocol; stub implementation
      returns canned payloads, validated by the output guardrail
- [x] LLM model and settings from config; prompts as versioned files
      (`prompts/<component>/vN.md`); no sampling parameters (current Claude
      models reject them — ADR-0010)
- [x] `guardrails/` — Presidio PII redaction (before the graph, so
      checkpoints hold no raw PII), untrusted-text fencing, injection
      heuristic, output schema validation (ADR-0007); input size limits live
      on the domain models
- [x] Checkpoint serializer allowlists VendorGate state types
- [x] Graph tests per route (low/high/blocked/manual review/injection/parse
      failure/timeout) through `interrupt` and resume; test that the compiled
      graph's edges match `docs/ARCHITECTURE.md`
- [x] Coverage gate in CI (80%)

**Done when:** a request runs through the compiled graph to a decision point
with stubs; rules have 100% branch coverage; each guardrail has a test proving
it blocks.

---

## Phase 3 — Human-in-the-loop and API

Goal: real approvals that survive restarts, with an audit trail.

- [x] Postgres checkpointer (`AsyncPostgresSaver`) with `checkpoint_serializer()`;
      tables created by `make migrate` (the `approval` interrupt exists since Phase 2)
- [x] FastAPI under `/v1`: `POST /requests`, `GET /requests/{id}`,
      `POST /requests/{id}/decision` (resumes with `Command(resume=...)`)
- [x] Contract upload (text, or PDF via `asyncio.to_thread`) with size and page limits.
      Upload by URL moved to Phase 8 (needs SSRF protection)
- [x] Final `act` node is deterministic: writes the decision and an
      append-only `audit_events` row in one transaction; never runs without an approval
- [x] `Idempotency-Key` on `POST /requests`; concurrent decisions on the same
      request → one succeeds, the other gets 409
- [x] RFC 9457 problem+json errors, body size limits, `/healthz` and
      `/readyz`, graceful shutdown. Rate limiting moved to Phase 4 (per caller)
- [x] Contract retention period and purge job (`make purge`)
- [x] SSE endpoint streaming progress events (for chat-style UX)
- [x] testcontainers Postgres for integration tests
- [x] Test: start request → stop app → restart → resume approval → completes
- [x] Test: a pending approval created under the previous `graph_version` resumes after an upgrade (ADR-0011)

**Done when:** the restart-and-resume and double-decision tests pass.

Decisions: ADR-0011 (graph state versioning), ADR-0012 (API execution model:
admission record, background runs, audit log as event log; single instance).

---

## Phase 4 — Identity propagation

Goal: authorization runs as the human, not the service.

- [x] JWT auth on the API (local dev issuer; RS256 keys in `.dev/`)
- [x] Caller identity in graph state, passed explicitly; `user_id` in the
      log context (ADR-0013 narrows ADR-0004's ContextVar)
- [x] Only users with `approver` role (and not the requester) can resume an
      approval
- [x] `GET /requests/{id}` and its event stream limited to the requester,
      approvers and admins (others get 404)
- [x] Rate limiting per caller (`sub`) on submissions and decisions
- [x] Decision `approver` and request `requester` taken from the token, not the body
- [x] Delegated token per agent call: user as `sub`, orchestrator as `act`,
      one agent as `aud`, five-minute lifetime (sent over A2A in Phase 5)
- [x] Tests: requester can't self-approve; missing role → 403; other users
      can't read a request; token propagates to downstream stub

**Done when:** authz tests pass and logs and delegated tokens carry the user
id on every hop. Traces carrying it are checked in Phase 6.

Decision: ADR-0013 (caller tokens in, delegated per-agent tokens out).

---

## Phase 5 — Specialist agents as A2A servers

Goal: three real agents, separate processes, speaking A2A. Built in three
steps, each reviewed and committed on its own (ADR-0014).

**5a — A2A plumbing and the AI Governance agent**

- [x] Shared A2A server base (agent card, JSON-RPC, health) on `a2a-sdk` 1.3;
      agents reject calls without a valid delegated token
- [x] AI Governance agent → assesses intended use against each framework
      pack with references; outputs `AIGovernanceAssessment` (ADR-0006)
- [x] A2A `SpecialistClient`; timeouts + one retry on transient errors;
      failure degrades to manual review, never a silent pass
- [x] Per-review mode (`stub` / `a2a` / `disabled`); per-review budget on
      time, LLM calls and output tokens
- [x] One multi-stage uv Dockerfile (non-root) for orchestrator and agents;
      Compose `app` profile; Trivy scan and CycloneDX SBOM in CI
- [x] Agent card contract test; integration test of the flow with the agent

**5b — Contract Risk agent**

- [x] ClauseLens as a local Compose service built from `../clauselens-mcp`
      (read-only; no changes to that repo)
- [x] Contract Risk agent → `segment_clauses`, classify, `verify_spans`;
      MCP client with tool allowlist and argument validation

**5c — Policy & Security agent**

- [x] AnchorAG changes (markdown ingestion, `collection`, MCP server) —
      separate plan, approved before touching `../anchorag` (ADR-0008)
- [x] Policy & Security agent → agentic RAG over `data/policies/` via
      AnchorAG MCP `search` on the `vendorgate-policies` collection
      (query rewrite → retrieve → self-check → cite); ADR-0015

**Done when:** `make run` serves all four services and a real request
completes with three live reviews in parallel.

---

## Phase 6 — Observability and cost

Goal: every request is measurable.

- [x] Spans carry the user id on every hop (Phase 4 follow-up); `user.id`,
      since `enduser.id` is deprecated in the semantic conventions
- [x] OpenTelemetry tracing: one trace spans orchestrator → A2A → MCP;
      span per graph node; export OTLP to collector → Jaeger
- [x] `trace_id` / `span_id` in every log line
- [x] OTel metrics: latency, errors, cost, failed reviews, dropped findings;
      documented SLOs with alert rules evaluated by Prometheus
- [x] MLflow: one run per request; per-step token usage, latency, cost;
      model + prompt version tags
- [x] `common/cost.py` — price table in config; cost per request in USD
- [x] Dashboard: MLflow runs (cost/request, tokens per step) and saved
      Prometheus queries (p50/p95 latency per agent) in `docs/OBSERVABILITY.md`
- [x] Event-loop guard: test that blocking work runs off-loop

Decision: ADR-0016 (OpenTelemetry end to end, MLflow per review, Prometheus
for SLOs).

**Done when:** one request shows a single connected trace in Jaeger and a
populated MLflow run with cost.

---

## Phase 7 — Evals and adversarial tests

Goal: claims backed by numbers.

- [x] `evals/datasets/golden.jsonl` — 30 cases (the 10 packs plus one-fact
      variants) with acceptable tiers, EU class and required findings
      (reduced from ~40 to fit a ~USD 5 API budget)
- [x] Assertion evals: tier accuracy, EU class, required and ruled-out
      finding categories, completeness; citations are enforced by the
      output guardrail, so dropped findings are counted instead
- [x] LLM-as-judge on rationale quality (rubric in `evals/rubrics/`); human
      calibration set in `evals/calibration/` still to be filled
- [x] Adversarial set: prompt injection inside contracts, PII in requests,
      off-domain requests — must not lower scores or leak PII
- [x] Compare 2 models (on 10 cases) / 2 prompt versions; results logged to MLflow
- [x] Results table committed to `docs/EVAL_RESULTS.md`
- [x] Policy retrieval evaluated separately (recall@5, MRR)

Decision: ADR-0017 (MLflow GenAI harness, labelled one-fact variants,
spending caps).

**Done when:** `make evals` runs end to end and results are in the README.

---

## Phase 8 — Docs and polish

- [x] Small web UI: submit a request, live SSE progress, cited findings,
      approve/reject (React + TypeScript + Vite, ADR-0020)
- [x] Contract upload by URL, with SSRF protection: HTTPS only, private and
      link-local addresses refused (checked after DNS resolution and on every
      redirect), size cap and timeout (ADR-0019)
- [x] README: problem, 30-second demo, architecture diagram, "what is an
      agent vs deterministic" table, eval + cost numbers, how to run,
      known limitations
- [x] ADRs up to date (index in `docs/adr/README.md`; ADR-0018 to 0021)
- [x] `docs/governance/` — per-agent and system-level documents: intended use,
      classification under each framework, model card, guardrails, transparency notes
- [x] `docs/RUNBOOK.md` — Postgres backup/restore, key rotation, stuck
      approvals, replaying a failed review
- [x] Prebuilt AnchorAG image (or lightweight embedding mode) so the demo
      fits the 10-minute target; measured. AnchorAG's models became settings
      and it gained a CPU Dockerfile (approved change in `../anchorag`);
      VendorGate builds it in Compose with small models (ADR-0021): about
      220MB of models instead of 4.5GB, a 2 min 45 s cold image build,
      `make demo` in 18 s once built, and the Policy agent back in the
      `app` profile.
- [x] Demo recording (`docs/demo.gif`)
- [x] Coverage ≥ 85% on core packages (gate raised to 85%)
- [x] Eval follow-ups: a `high` tier recommends manual review (ADR-0018);
      AnchorAG searches bounded so they no longer time out under load

**Done when:** a stranger can clone, `make up && make run`, and see a full
review in under 10 minutes.

Out of scope (listed as limitations): multi-tenancy, approver notifications,
SSO with a real identity provider, HA Postgres, hosted deployment.

---

## Optional — SAP signal

- [ ] Tiny CAP (Node) app on BTP trial exposing an MCP tool via
      `@cap-js/mcp`, called by one specialist
