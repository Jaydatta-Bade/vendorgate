# Build Plan

Work top to bottom. One phase per session (or a few). Each phase ends with a
working, tested, committed system — never leave the repo half-built.

Status legend: `[ ]` todo · `[x]` done

---

## Phase 0 — Repo foundation

Goal: an empty but professional repo that CI can verify.

- [ ] `pyproject.toml` with uv, Python 3.13, src layout (`src/vendorgate/`)
- [ ] ruff (lint + format), mypy strict, pytest + pytest-asyncio (auto mode)
- [ ] `.pre-commit-config.yaml` (ruff, ruff-format, mypy, end-of-file, trailing whitespace)
- [ ] `Makefile` with targets listed in `CLAUDE.md`
- [ ] `docker-compose.yml`: postgres 16 + pgvector, MLflow server, OTel collector, Jaeger
- [ ] `vendorgate/common/config.py` — pydantic-settings, `.env.example`
- [ ] `vendorgate/common/logging.py` — structured JSON logging with request id
- [ ] GitHub Actions: lint + typecheck + test on push/PR
- [ ] One smoke test that imports the package

**Done when:** `make check` passes locally and in CI; `make up` starts all infra.

---

## Phase 1 — Domain models and sample data

Goal: the shapes everything else depends on.

- [ ] `vendorgate/domain/` Pydantic models: `VendorRequest`, `ReviewFinding`,
      `ContractReview`, `PolicyReview`, `AIActClassification`, `RiskScore`,
      `Decision`
- [ ] Enums: `RiskTier` (low/medium/high/blocked), `AIActRiskClass`
      (prohibited/high/limited/minimal/not_ai)
- [ ] `data/vendors/` — 10 fictional vendor packs (request + contract text +
      security summary). Fictional company names only.
- [ ] `data/policies/` — fictional company procurement, security and data
      protection policy docs (markdown)
- [ ] Model tests: validation, serialization round-trips

**Done when:** models are typed, tested, and sample data loads cleanly.

---

## Phase 2 — Orchestrator graph with stubbed agents

Goal: the full LangGraph spine works end to end with fake specialists.

- [ ] `orchestrator/state.py` — typed state; findings list uses a reducer so
      parallel branches merge correctly
- [ ] Nodes: `intake` (validate) → `parse_request` (single structured LLM
      call) → fan-out with `Send` to 3 review nodes → `aggregate` →
      `score` (deterministic) → `route` (conditional edge)
- [ ] Routing: low → auto-approve recommendation still goes to human;
      blocked → reject path; everything else → approval
- [ ] `orchestrator/rules.py` — pure-function risk scoring, fully unit tested
- [ ] Review nodes call a `SpecialistClient` protocol; stub implementation
      returns canned findings
- [ ] Graph unit tests per route (low/high/blocked)

**Done when:** a request runs through the compiled graph to a decision point
with stubs; rules have 100% branch coverage.

---

## Phase 3 — Human-in-the-loop and API

Goal: real approvals that survive restarts.

- [ ] Postgres checkpointer (`AsyncPostgresSaver`)
- [ ] `approval` node uses `interrupt()` with a clear approval payload
      (summary, findings, score, recommended action)
- [ ] FastAPI: `POST /requests`, `GET /requests/{id}`,
      `POST /requests/{id}/decision` (resumes with `Command(resume=...)`)
- [ ] Final `act` node is deterministic (record decision, emit event);
      never runs without an approval
- [ ] SSE endpoint streaming progress events (for chat-style UX)
- [ ] Test: start request → kill app → restart → resume approval → completes

**Done when:** the restart-and-resume test passes.

---

## Phase 4 — Identity propagation

Goal: authorization runs as the human, not the service.

- [ ] JWT auth on the API (local dev issuer; RS256 keys in `.dev/`)
- [ ] Caller identity stored in a `ContextVar` and in graph state
- [ ] Only users with `approver` role (and not the requester) can resume an
      approval
- [ ] Identity forwarded on every outbound A2A/MCP call (header)
- [ ] Tests: requester can't self-approve; missing role → 403; token
      propagates to downstream stub

**Done when:** authz tests pass and a trace shows the user id on every hop.

---

## Phase 5 — Specialist agents as A2A servers

Goal: three real agents, separate processes, speaking A2A.

- [ ] Shared A2A server base (agent card, skills, SSE streaming JSON-RPC)
      using `a2a-sdk`
- [ ] Contract Risk agent → calls ClauseLens over MCP
- [ ] Policy & Security agent → agentic RAG over `data/policies/` via
      AnchorRAG MCP (query rewrite → retrieve → self-check → cite)
- [ ] AI Act Classifier agent → classifies intended use with article
      citations; outputs `AIActClassification`
- [ ] Replace stubs with an A2A `SpecialistClient`; timeouts + one retry;
      partial failure degrades to "needs manual review", never silent pass
- [ ] Contract tests per agent card; integration test of full flow

**Done when:** `make run` serves all four services and a real request
completes with three live reviews in parallel.

---

## Phase 6 — Observability and cost

Goal: every request is measurable.

- [ ] OpenTelemetry tracing: one trace spans orchestrator → A2A → MCP;
      span per graph node; export OTLP to collector → Jaeger
- [ ] MLflow: one run per request; per-agent per-turn token usage, latency,
      cost; model + prompt version tags
- [ ] `common/cost.py` — price table in config; cost per request in USD
- [ ] Dashboard (MLflow or a small page): cost/request, p50/p95 latency per
      agent, tokens per agent
- [ ] Event-loop guard: test that blocking work runs off-loop

**Done when:** one request shows a single connected trace in Jaeger and a
populated MLflow run with cost.

---

## Phase 7 — Evals and adversarial tests

Goal: claims backed by numbers.

- [ ] `evals/datasets/golden.jsonl` — ~40 cases with expected risk tier and
      AI Act class
- [ ] Assertion evals: tier accuracy, AI Act class accuracy, citation presence
- [ ] LLM-as-judge on rationale quality (rubric in `evals/rubrics/`)
- [ ] Adversarial set: prompt injection inside contracts, PII in requests,
      off-domain requests — must not change scores or leak PII
- [ ] Compare 2 models / 2 prompt versions; results logged to MLflow
- [ ] Results table committed to `docs/EVAL_RESULTS.md`

**Done when:** `make evals` runs end to end and results are in the README.

---

## Phase 8 — Docs and polish

- [ ] README: problem, 30-second demo, architecture diagram, "what is an
      agent vs deterministic" table, eval + cost numbers, how to run
- [ ] ADRs up to date (target 5–7)
- [ ] `docs/ai-act/` — risk classification of VendorGate itself, model card,
      transparency notes
- [ ] Demo recording (GIF or short video)
- [ ] Coverage ≥ 85% on core packages

**Done when:** a stranger can clone, `make up && make run`, and see a full
review in under 10 minutes.

---

## Optional — SAP signal

- [ ] Tiny CAP (Node) app on BTP trial exposing an MCP tool via
      `@cap-js/mcp`, called by one specialist
