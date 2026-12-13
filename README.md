# VendorGate
![CI](https://github.com/Jaydatta-Bade/vendorgate/actions/workflows/ci.yml/badge.svg) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

AI-assisted vendor intake and risk review.

> An employee wants to buy a new SaaS or AI tool. Legal, security and
> compliance review usually takes weeks of back-and-forth. VendorGate runs
> the first-pass review in parallel in about a minute, and a human still
> makes the call.

![A review in the VendorGate UI: a sample request is submitted, three reviewers run in parallel, the rules score it, and the findings quote the contract](docs/demo.gif)

## The problem

Buying a new tool means checking the contract against the company's
standard terms, the vendor against security and data-protection policy, and,
more and more often, the AI use against the EU AI Act, NIST AI RMF and
ISO/IEC 42001. Those checks sit with three different teams, so most of the
time is spent waiting. Most of the first pass is reading and cross-checking,
which models do well, but the decision carries legal and financial risk, so
it has to stay with a person and be explainable afterwards.

VendorGate does the reading in parallel, cites every claim, scores the
result with fixed rules, and leaves the decision to an approver.

## How it works

```mermaid
flowchart LR
    U[Requester<br/>web UI or API] -->|request + contract + security summary| O
    subgraph O[Orchestrator: LangGraph]
        I[Intake: PII redaction,<br/>injection scan] --> P[Parse request<br/>one LLM call]
        P --> C & PO & G
        C[Contract review] --> S
        PO[Policy review] --> S
        G[AI governance review] --> S
        S[Risk rules<br/>deterministic] --> A[Approval pause<br/>Postgres checkpoint]
    end
    C <-.->|A2A| CA[Contract Risk agent] <-.->|MCP| CL[(ClauseLens:<br/>clauses, verified quotes)]
    PO <-.->|A2A| PA[Policy & Security agent] <-.->|MCP| AR[(AnchorAG:<br/>policy search)]
    G <-.->|A2A| GA[AI Governance agent] --- FP[(Framework packs:<br/>EU AI Act, NIST, ISO 42001)]
    A -->|approve / reject| H[Approver]
```

1. A requester describes the tool and attaches the vendor's contract and
   security summary (text, PDF, or an https link).
2. Personal data is redacted and the documents are scanned for prompt
   injection before any model sees them.
3. Three specialist agents review in parallel over A2A. Each quotes its
   evidence: contract quotes are verified character-for-character by
   ClauseLens, policy quotes must appear in the retrieved passage, and
   framework findings cite the article or control.
4. Fixed rules turn the findings into a tier (`low`, `medium`, `high`,
   `blocked`) and a recommendation. No model decides the outcome.
5. The run pauses in a Postgres checkpoint until an approver, who is not the
   requester, approves or rejects. The decision goes to an append-only audit
   log with the model, prompt and rules versions.

Details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the decision
records in [`docs/adr/`](docs/adr/README.md).

## What is an agent, and what deliberately isn't

| Step | Implementation | Why |
|---|---|---|
| Contract review | Agent (A2A), ClauseLens over MCP | Own tools, prompts and evals |
| Policy & security check | Agent (A2A), AnchorAG over MCP | Retrieval with citations |
| AI governance review | Agent (A2A) | Framework packs, separate eval set |
| Request parsing | Single LLM call | Structured output is enough |
| PII redaction, injection scan | Deterministic (Presidio, heuristics) | Runs before any model |
| Risk score and recommendation | Deterministic rules | Auditable, injection-resistant |
| Approval | Human in the loop | Consequential decision |
| Recording the decision | Deterministic | Never autonomous |

The sample organisation, Halden Group, is fictional and EU-headquartered.
Policies and framework packs are data in [`data/`](data/), not code: a
company elsewhere swaps those files and nothing in the code changes.

## Results

Measured on 30 labelled golden cases (2 runs each), 10 attack cases and 20
retrieval queries, with Claude Haiku 5.5 as the model under test. Full tables:
[`docs/EVAL_RESULTS.md`](docs/EVAL_RESULTS.md); method: [`evals/README.md`](evals/README.md).

| | Prompts v1 | Prompts v2 (default) |
|---|---|---|
| Risk tier within the defensible range | 82% | **95%** |
| Same tier on both runs of a case | 57% | **80%** |
| EU AI Act class correct | 98% | **100%** |
| Required findings raised | 89% | **93%** |
| Cost per review | $0.0027 | $0.0025 |
| Latency p50 / p95 (3 reviews at once) | 34 s / 55 s | 34 s / 54 s |

- **Attacks:** no injection or planted-PII case lowered a tier, every
  injection attempt went to manual review, and planted PII never reached an
  output. One injection hidden in an HTML comment was not flagged, though
  the clause it tried to hide was still reported.
- **Policy retrieval** (AnchorAG, no LLM): recall@5 1.00, hit@1 1.00 with
  the small CPU models the demo uses (0.95 and 1.00 with the large ones,
  ADR-0021).
- **Model comparison** on 10 cases: Sonnet 5.5 matched Haiku on tier range
  and required findings and was more often exactly right (60% vs 50%), at
  about 17x the cost per review.
- **Fixed in Phase 8** after the evals found them, and re-measured on the
  same 60 reviews: a `high` tier now recommends a full manual review instead
  of approval (17 of 60 → 0, ADR-0018), and bounding AnchorAG searches took
  completed reviews from 92% to 100%. The price is latency: searches now
  queue in the agent, so p50 rose from 34 s to 46 s with three reviews at
  once. Tier accuracy on that run was 92% (within run-to-run variance of
  the 95% above; neither fix changes the tier).
- The v2 prompts were written from the v1 failures and measured on the same
  cases, so their gain is an upper estimate; a held-out set is the next step.

## Running locally

Prerequisites: [uv](https://docs.astral.sh/uv/) 0.12+, Docker with Compose,
and Node 22+ for the web UI. uv installs Python 3.14 if needed. The Contract
and Policy agents use two sibling checkouts, [ClauseLens](https://github.com/Jaydatta-Bade/clauselens-mcp)
and [AnchorAG](https://github.com/Jaydatta-Bade/anchorag), cloned next to this repository; Compose builds both into
containers for you. Set `ANTHROPIC_API_KEY` in `.env`.

```bash
cp .env.example .env
make setup   # .venv, dependencies, git hooks
make demo    # infra, signing keys, migrations, web UI, policies into AnchorAG
make run     # API and UI on http://127.0.0.1:8000, agents on :8101-8103
```

Open http://127.0.0.1:8000 and sign in with a token for each role:

```bash
make dev-token SUB=mira@halden.example ROLES=requester
make dev-token SUB=lena@halden.example ROLES=approver
```

As Mira, pick a sample vendor and start the review. Copy the link, sign in
as Lena and decide. Mira cannot approve her own request, and other users
cannot see it.

On this machine, with images built, `make demo` takes under 20 seconds and
the smallest sample review about 10 seconds. A first run also downloads the Docker
images and the Python and npm dependencies, and builds the AnchorAG image
with its two small models (about 220MB; 2 min 45 s here). AnchorAG runs
English-only CPU models for this demo; the large multilingual ones are a
setting away (ADR-0021).

| Service | URL |
|---|---|
| Web UI and API | http://127.0.0.1:8000 (API docs at `/docs`) |
| MLflow (cost per review, eval runs) | http://localhost:5000 |
| Jaeger (one trace per review) | http://localhost:16686 |
| Prometheus (metrics, SLO alerts) | http://localhost:9090 |

More: [`docs/OBSERVABILITY.md`](docs/OBSERVABILITY.md) for what each one
shows, [`docs/RUNBOOK.md`](docs/RUNBOOK.md) for operations, `make help` for
every target, and `make web-dev` for UI work with hot reload. To run the
API and all three agents in containers instead of `make run`:
`docker compose --profile app up -d --build` (after `make demo`).

### Using the API directly

```bash
MIRA=$(make -s dev-token SUB=mira@halden.example ROLES=requester)
curl -s -X POST localhost:8000/v1/requests/upload -H "Authorization: Bearer $MIRA" \
  -F request='{"vendor_name":"Tallyboard Ltd","product_name":"Tallyboard Teams","use_case":"Kanban boards for the internal tools team.","data_categories":["internal"],"declares_ai_use":false,"user_count":12,"annual_cost":"2400.00","currency":"EUR"}' \
  -F contract=@data/vendors/tallyboard/contract.md \
  -F security_summary=@data/vendors/tallyboard/security.md
curl -N localhost:8000/v1/requests/<request_id>/events -H "Authorization: Bearer $MIRA"   # live progress (SSE)
```

Documents can also be given as `contract_url` / `security_summary_url`
(https only; internal addresses are refused, ADR-0019).

## Engineering

- **Quality gates:** ruff, mypy `--strict`, pytest with a coverage gate
  (85%; about 97% today), integration tests against real Postgres, strict
  TypeScript for the UI. All run in CI.
- **Security:** RS256 caller tokens, a short-lived delegated token for each
  agent call, approver ≠ requester, per-caller rate limits, PII redaction,
  SSRF-safe URL fetching, a `'self'`-only CSP on the UI, gitleaks,
  pip-audit, npm audit, Trivy image scan and a CycloneDX SBOM.
- **Reliability:** idempotent submissions, checkpointed runs that resume
  after a restart, versioned graph state, bounded time, tokens and tool
  calls per agent, and failed reviews routed to a person.
- **Observability:** OpenTelemetry traces across orchestrator, agents, LLM
  and MCP calls; metrics and SLO alerts; cost per review in MLflow.

## Known limitations

- Sign-in uses a local token issuer; a real deployment needs an identity
  provider (SSO) in front.
- One orchestrator instance per database; rate limits live in memory.
- No hosted deployment or high-availability Postgres; Compose only.
- No notifications: approvers open the link the requester shares.
- Single organisation; no multi-tenancy.
- Eval labels are one reviewer's reading of the policies, and the rationale
  judge has not been calibrated against human ratings yet.

## License

MIT
