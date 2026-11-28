# VendorGate

AI-assisted vendor intake and risk review. An employee requests a new SaaS/AI
tool; specialist agents review the contract, company policy fit and AI
governance (EU AI Act, NIST AI RMF, ISO/IEC 42001) in parallel; deterministic rules score the result; a human approves or
rejects. First-pass review drops from weeks to minutes, and a human still owns
the decision.

This is a portfolio project. Code quality, tests and docs matter as much as
features — a senior reviewer will read it cold.

## Read first

- `docs/PLAN.md` — phased build plan. **Work one phase at a time.**
- `docs/ARCHITECTURE.md` — components, state, contracts.
- `docs/adr/` — decisions already made. Don't contradict an accepted ADR;
  propose a new one instead.

## How to work in this repo

1. Start each session by reading `docs/PLAN.md` and finding the current phase
   (first phase with unchecked boxes).
2. Before coding a phase, post a short plan of files you'll touch and wait for
   approval.
3. Write tests alongside code. A phase is done only when its acceptance
   criteria pass and `make check` is green.
4. Tick the boxes in `docs/PLAN.md` when done. Add an ADR for any non-obvious
   decision.
5. Stop at the end of a phase. Summarize what changed and what's next. Do not
   start the next phase unprompted.
6. Library APIs move fast (LangGraph, a2a-sdk, MCP SDK, MLflow). Check current
   docs (context7 or official docs) before writing integration code — don't
   rely on memory.
7. Never touch `../anchorag` or `../clauselens-mcp` without asking. They are
   separate repos consumed over MCP.

## Code style

- Clean, modular, idiomatic Python. Code should read like it was written by a
  careful senior engineer, not generated.
- Short comments only where intent isn't obvious. No narrating comments
  ("# Now we loop over...").
- Google-style docstrings on public functions and classes. Keep them brief.
- Full type hints; `mypy --strict` must pass. Pydantic v2 models for all
  external contracts.
- Async all the way down in services. Blocking calls (PDF parsing, sync
  drivers) go through `asyncio.to_thread`.
- Small modules with one responsibility. No god files, no `utils.py` dumping
  ground.
- No print statements; use the structured logger in `vendorgate.common.logging`.
- No hardcoded secrets or model names — everything via settings.
- Prefer boring, explicit code over clever abstractions.

## Stack

Python 3.14 · uv · FastAPI · LangGraph · langgraph-checkpoint-postgres ·
a2a-sdk · MCP Python SDK · Pydantic v2 · Presidio · Postgres 16 + pgvector · MLflow ·
OpenTelemetry · pytest + pytest-asyncio · ruff · mypy · pre-commit ·
GitHub Actions · Docker Compose · React + TypeScript + Vite (web UI)

## Commands

```bash
make setup      # uv sync + pre-commit install
make up         # docker compose: postgres, mlflow, otel collector, jaeger, prometheus
make down       # stop infra (volumes kept)
make migrate    # alembic upgrade head + LangGraph checkpoint tables
make ingest-policies  # load data/policies into AnchorAG (sibling checkout)
make purge      # delete document text past the retention period
make dev-keys   # local signing keys in .dev/ (once)
make dev-token  # print a dev token: SUB=<user> ROLES="requester approver"
make demo       # first-time prep: infra, keys, migrations, web UI, policies
make run        # orchestrator API + web UI (:8000) and the agent servers
make web        # build the web UI into web/dist
make web-dev    # web UI with hot reload on :5173
make test       # pytest (integration tests need Docker)
make check      # ruff + mypy + pytest (what CI runs)
make audit      # pip-audit against the locked dependencies
make evals      # golden-set + adversarial evals, logs to MLflow
```

(Makefile targets are created in Phase 0; keep this list accurate.)

## Ports

| Service | Port |
|---|---|
| Orchestrator API and web UI | 8000 |
| Web UI dev server (`make web-dev`) | 5173 |
| Contract Risk agent (A2A) | 8101 |
| Policy & Security agent (A2A) | 8102 |
| AI Governance agent (A2A) | 8103 |
| ClauseLens MCP (Compose) | 8110 |
| AnchorAG MCP (Compose, built from ../anchorag) | 8120 |
| MLflow | 5000 |
| Jaeger UI | 16686 |
| Prometheus | 9090 |
| OTel collector (OTLP gRPC / HTTP) | 4317 / 4318 |
| Postgres | 5432 |
