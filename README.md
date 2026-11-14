# VendorGate

AI-assisted vendor intake and risk review.

> An employee wants to buy a new SaaS or AI tool. Legal, security and
> compliance review usually takes weeks of back-and-forth. VendorGate runs
> the first-pass review in parallel in minutes — and a human still makes
> the call.

**Status:** under active development. See [`docs/PLAN.md`](docs/PLAN.md).

## How it works

Three specialist agents review each request in parallel over the A2A
protocol: contract risk (via the ClauseLens MCP server), policy and security
fit (agentic RAG via the AnchorAG MCP server), and AI governance against the
EU AI Act, NIST AI RMF and ISO/IEC 42001. Deterministic rules turn their findings into a risk tier,
and an approver accepts or rejects through a human-in-the-loop checkpoint.

The sample organisation, Halden Group, is fictional and EU-headquartered, so
its policies require EU data residency and set spend limits in EUR. Policies
and framework packs are data in [`data/`](data/), not code: a company in
another region swaps those files and nothing in the code changes. Requests
carry their own currency and are never converted; a request in a different
currency from the spend limits goes to a human.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the decision records
in [`docs/adr/`](docs/adr/).

## What is an agent, and what deliberately isn't

| Step | Implementation | Why |
|---|---|---|
| Contract review | Agent (A2A) | Own tools, prompts and evals |
| Policy & security check | Agent (A2A) | Agentic RAG with citations |
| AI governance review | Agent (A2A) | Framework packs, separate eval set |
| Request parsing | Single LLM call | Structured output is enough |
| Risk score | Deterministic rules | Auditable, injection-resistant |
| Approval | Human-in-the-loop | Consequential decision |
| Recording the decision | Deterministic | Never autonomous |

## Results

_Eval accuracy, cost per request and p50/p95 latency will be published here
after Phase 7._

## Running locally

Prerequisites: [uv](https://docs.astral.sh/uv/) 0.12+ and Docker with Compose.
uv installs Python 3.14 if you don't have it.

```bash
cp .env.example .env
make setup   # create .venv, install dependencies and git hooks
make up      # Postgres + pgvector, MLflow, OTel collector, Jaeger
make migrate # apply database migrations and LangGraph checkpoint tables
make check   # lint, type check, tests (integration tests start their own Postgres in Docker)
make run     # orchestrator API on http://localhost:8000
```

| Service | URL |
|---|---|
| Orchestrator API docs | http://localhost:8000/docs |
| MLflow | http://localhost:5000 |
| Jaeger UI | http://localhost:16686 |

`make down` stops the containers and keeps their data volumes.

If a port is already taken (a local Postgres on 5432, or macOS AirPlay
Receiver on 5000), set the matching `*_HOST_PORT` in `.env` and update the
URLs above it.

### Try a review

Submit a sample request, wait for the review to pause, then decide on it:

```bash
uv run python -c "import json; from vendorgate.packs import load_vendor_pack as l; p = l('hirelens'); print(json.dumps({'request': p.request.model_dump(mode='json', exclude={'request_id', 'submitted_at'}), 'documents': p.documents.model_dump(mode='json')}))" > /tmp/hirelens.json
curl -s -X POST localhost:8000/v1/requests -H 'content-type: application/json' --data @/tmp/hirelens.json
curl -N localhost:8000/v1/requests/<request_id>/events     # progress as Server-Sent Events
curl -s localhost:8000/v1/requests/<request_id>             # score and findings once awaiting_decision
curl -s -X POST localhost:8000/v1/requests/<request_id>/decision -H 'content-type: application/json' \
  -d '{"outcome": "approved", "approver": "lena.approver@halden.example"}'
```

Current limits: the API has no authentication until Phase 4 and listens on
localhost only; the three specialist reviews are stubs until Phase 5, so
findings come only from the intake injection scan. `make purge` deletes
document text past `VENDORGATE_CONTRACT_RETENTION_DAYS`. See
[`docs/PLAN.md`](docs/PLAN.md).

## License

MIT
