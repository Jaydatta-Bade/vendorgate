# Architecture

## Problem

A team wants to buy a new SaaS or AI tool. Legal reviews the contract,
security checks it against policy, compliance asks how the AI use is governed.
Today that's weeks of email. VendorGate runs the first-pass review in parallel
and hands a human a scored, cited summary to approve or reject.

## Components

```
 Requester (API / web UI, JWT)
        │
 ┌──────▼──────────────────────────────────────────────┐
 │ Orchestrator  (FastAPI + LangGraph, :8000)           │
 │ intake → parse_request → fan-out → aggregate         │
 │ → score (rules) → approval (interrupt) → act         │
 └───┬──────────────────┬──────────────────┬───────────┘
     │ A2A              │ A2A              │ A2A
┌────▼────────────┐ ┌───▼──────────────┐ ┌─▼─────────────────┐
│ Contract Risk   │ │ Policy & Security│ │ AI Governance     │
│ :8101           │ │ :8102            │ │ :8103             │
│ └ MCP:ClauseLens│ │ └ MCP:AnchorAG   │ │ └ framework packs │
└─────────────────┘ └──────────────────┘ └───────────────────┘

 Postgres (checkpoints, records) · MLflow · OTel collector → Jaeger, Prometheus
```

| Component | Agent or code | Responsibility |
|---|---|---|
| Web UI (`web/`) | code | React + TypeScript, built by Vite, served by the API at `/`: submit, live progress, cited findings, decide (ADR-0020) |
| API (`vendorgate.api`) | code | `/v1` routes, problem+json errors, body limit, SSE progress |
| ingest (`vendorgate.ingest`) | code | PDF and UTF-8 text extraction; documents fetched from https URLs under SSRF rules (ADR-0019) |
| `ReviewWorker` | code | Run threads in the background, record progress, recover after restarts (ADR-0012) |
| runner | code | Redact PII before the graph starts; validate decisions and graph version before resuming |
| auth (`vendorgate.auth`) | code | Verify caller JWTs, access rules, per-caller rate limits, delegated agent tokens (ADR-0013) |
| store (`vendorgate.store`) | code | `requests`, `decisions`, append-only `audit_events` in Postgres |
| `intake` | code | Scan for prompt injection, initialise state (caller identity in Phase 4) |
| `parse_request` | 1 LLM call | Structured extraction: summary, affected groups, automated decisions, open questions |
| Contract Risk | agent (A2A, :8101) | Clauses from ClauseLens, one LLM call to name risky ones, quotes verified verbatim |
| Policy & Security | agent (A2A, :8102) | Planned searches over AnchorAG, one follow-up round, quotes checked against the cited passage |
| AI Governance | agent (A2A, :8103) | Intended use against EU AI Act, NIST AI RMF and ISO/IEC 42001 packs (ADR-0006); one LLM call, findings built from the packs |
| `aggregate` | code | Merge intake and review findings; dedupe; stable order |
| `score` | code | Deterministic rules → `RiskScore` with tier and recommendation (ADR-0002) |
| `approval` | HITL | `interrupt()`; approver resumes via API |
| `act` | code | Write the decision, its audit row and final status in one transaction. Never runs unapproved |

## Graph

```mermaid
flowchart TD
    START([START]) --> intake
    intake --> parse_request
    parse_request -. "Send(ReviewTask)" .-> contract_review
    parse_request -. "Send(ReviewTask)" .-> policy_review
    parse_request -. "Send(ReviewTask)" .-> ai_governance_review
    contract_review --> aggregate
    policy_review --> aggregate
    ai_governance_review --> aggregate
    aggregate --> score
    score --> approval
    approval -- "interrupt() / Command(resume)" --> act
    act --> END([END])
```

- The graph is a DAG: there are no cycles. Specialist retries live inside the
  `SpecialistClient`, not as graph edges.
- `parse_request` fans out with `Send`; the three review branches run in
  parallel and fan back in at `aggregate`. `Send` is used for a fixed three
  branches so that each specialist receives only its `ReviewTask`, never the
  whole state.
- `score` → `approval` is a plain edge. Every outcome goes to a human, so the
  route is data (`RiskScore.recommendation`), not graph topology (ADR-0010).
- `approval` pauses the run. The checkpoint is persisted (ADR-0003) and a
  later `Command(resume=...)` continues the same thread, possibly days later
  and after a restart.
- `tests/orchestrator/test_graph_diagram.py` compares this diagram's edges,
  including which are `Send` edges, with the compiled graph, so the two
  cannot drift.

## Graph state

```python
class ReviewState(TypedDict):  # vendorgate/orchestrator/state.py
    graph_version: str
    caller: Caller  # who submitted; delegated agent tokens are minted for them
    request: VendorRequest  # PII-redacted before the graph starts
    documents: ReviewDocuments  # PII-redacted before the graph starts
    intake_findings: list[ReviewFinding]
    parsed: ParsedRequest | None
    contract_review: ContractReview | None
    policy_review: PolicyReview | None
    ai_governance_review: AIGovernanceAssessment | None
    failures: Annotated[list[StepFailure], operator.add]
    dropped_findings: Annotated[int, operator.add]
    findings: list[ReviewFinding]  # merged and ordered by aggregate
    score: RiskScore | None
    decision: Decision | None
```

- Each review branch writes its own key, so parallel branches never write
  the same value. Only `failures` and `dropped_findings`, which several
  branches can write, use reducers.
- Dependencies (parser, specialist client, limits) are passed per run as
  `Runtime[ReviewContext]`, not stored in state.
- Checkpoints use a serializer that only rebuilds VendorGate's own state
  types (`orchestrator/checkpoint.py`).
- Redaction runs in `orchestrator/runner.py` before `invoke`, because
  LangGraph checkpoints the input before the first node runs. A test checks
  that no checkpoint holds raw PII.

## Request lifecycle

```mermaid
stateDiagram-v2
    [*] --> running: POST /v1/requests (row inserted, then run started)
    running --> awaiting_decision: graph pauses at approval
    running --> failed: unexpected error, or lost before first checkpoint
    awaiting_decision --> deciding: POST decision claims the request
    deciding --> decided: act commits decision + audit row
    deciding --> awaiting_decision: decision refused before resume
    decided --> [*]
    failed --> [*]
```

- Every transition is a conditional `UPDATE`, so a second concurrent decision
  finds the request already `deciding` and gets 409 (ADR-0012).
- Each transition and each finished graph step appends to `audit_events`,
  which a trigger keeps append-only. The SSE endpoint streams that table.
- On start-up the worker resumes requests left `running` or `deciding` from
  their last checkpoint (`durability="sync"`). One instance per database
  until runs are leased.
- A paused run resumes only if its `graph_version` is in
  `RESUMABLE_GRAPH_VERSIONS` (ADR-0011).

## Routing

`score` sets `RiskScore.recommendation`; every path continues to `approval`.

| Rules outcome | Recommendation |
|---|---|
| `blocked` (critical finding or EU AI Act prohibited use) | reject |
| `high`, a step failed, suspected injection, or cost in another currency | manual review (ADR-0018) |
| `low` / `medium` otherwise | approve, with the tier and reasons |

Every path ends at a human. Nothing is auto-approved.

## Protocols: A2A for agents, MCP for tools

See ADR-0008.

```
Orchestrator ──A2A──▶ Contract Risk ──────MCP──▶ ClauseLens (local container)
             ──A2A──▶ Policy & Security ──MCP──▶ AnchorAG (local container; collection: vendorgate-policies)
             ──A2A──▶ AI Governance (framework packs are local data)
```

- **A2A** delegates a whole review to an agent with its own LLM loop, prompts,
  evals and owner.
- **MCP** exposes deterministic tools to an agent. ClauseLens and AnchorAG are
  tools, not agents: the specialist does the reasoning and needs the raw
  evidence to cite.

## Data sources

- **Contracts** arrive with each request as text, as an uploaded PDF or
  text file, or as an https URL fetched under the SSRF rules of ADR-0019
  (public addresses only, checked on every redirect, connection pinned to
  the checked address). PDF text is extracted off the event loop with page
  and size limits. After redaction the text is stored only in
  the review's checkpoints and passed to the Contract Risk agent. ClauseLens
  segments and verifies spans in memory and retains nothing. `make purge`
  deletes a finished request's checkpoints after `contract_retention_days`;
  the request, decision and audit rows hold no document text.
- **Policies** are company documents in `data/policies/`, ingested once into
  AnchorAG's `vendorgate-policies` collection (`make ingest-policies`) and
  retrieved through its MCP `search` tool. Findings cite the policy and
  section, not AnchorAG's chunk ids, which change on re-ingestion (ADR-0015).
- **Framework packs** live in `data/frameworks/` and are versioned with the
  code.

## Contracts

- **Domain models** — `vendorgate.domain` defines every shape that crosses a
  boundary: `VendorRequest`, cited `ReviewFinding`s, `ContractReview`,
  `PolicyReview`, `AIGovernanceAssessment`, `RiskScore` and `Decision`.
  Models are frozen, reject unknown fields, and use closed enums (ADR-0009).
- **Orchestrator API** — `POST /v1/requests` (JSON, `202` + `Location`,
  optional `Idempotency-Key`), `POST /v1/requests/upload` (multipart),
  `GET /v1/requests/{id}`, `GET /v1/requests/{id}/events` (SSE, resumable with
  `Last-Event-ID`), `POST /v1/requests/{id}/decision`, `/healthz`, `/readyz`.
  Errors are RFC 9457 `application/problem+json`; validation errors never
  echo the submitted input. Every `/v1` route needs a bearer token (see
  Identity); `/healthz` and `/readyz` do not.
- **A2A** — each specialist publishes an agent card at
  `/.well-known/agent-card.json` with one skill and a bearer security
  scheme (`a2a-sdk` 1.3, JSON-RPC, non-streaming). Input is one data part
  holding the `ReviewTask`; output is a data artifact on the completed task,
  validated by the orchestrator's output guardrail. A failed task carries
  its reason. See ADR-0014.
- **MCP** — ClauseLens (`segment_clauses`, `verify_spans`) and AnchorAG
  (`search`) consumed as tool servers over streamable HTTP. Each
  agent has a per-server tool allowlist and argument size limit; the user
  it acts for is sent as `X-VendorGate-User` for the server's logs.
  Both run as local containers built from their sibling checkouts
  (`../clauselens-mcp`, `../anchorag`) and publish their ports on 127.0.0.1
  only. AnchorAG's image carries small CPU models and keeps its index in an
  `anchorag` database on VendorGate's Postgres (ADR-0021).

## Identity

See ADR-0004 and ADR-0013.

```
Client ── RS256 JWT (iss, aud=vendorgate-api, sub, exp, roles) ──► API
             Caller(sub, roles) → graph state `caller`; user_id in log context
Review node ── token per agent: sub=user, act.sub=vendorgate-orchestrator,
               aud=vendorgate-agent-<kind>, 5 min ──► specialist agent
```

| Action | Allowed |
|---|---|
| Submit | `requester` role; the requester is the token's `sub` |
| Read a request or its events | the requester, `approver`, `admin` (others: 404) |
| Decide | `approver` role and not the requester; the approver is the token's `sub` |

Submissions and decisions are rate limited per `sub`. The orchestrator never
forwards the user's token: delegated tokens still work after a restart and
are valid for one agent only.

## Guardrails

Controls are enforced in code, not prompts. See ADR-0007 for the full table.

- PII is redacted before any LLM call or checkpoint and never logged.
  Requester free text gets name detection plus pattern recognizers; vendor
  documents get pattern recognizers only, because the small spaCy model
  mislabels terms such as "AES-256" as names.
- Vendor documents are untrusted data: fenced in prompts, scanned for
  injection attempts, and unable to set the tier because scoring is rules-only.
- Every agent output is schema-validated; findings without a verified citation
  are dropped and counted.
- Each agent has a tool allowlist, timeouts and a per-request budget. The
  Policy agent also caps searches in flight across reviews, so AnchorAG is
  not overloaded into timeouts (ADR-0015).
- Document URLs are fetched only from public addresses (ADR-0019); the web
  UI runs under a `'self'`-only Content-Security-Policy and renders vendor
  text as text (ADR-0020).

## Observability

Details, metric names, queries and SLOs: [`OBSERVABILITY.md`](OBSERVABILITY.md);
decisions: ADR-0016.

- One OTel trace per review run across the orchestrator, the agents and
  their MCP calls: a span per graph node, per A2A call, per LLM call (from
  the Anthropic SDK, no prompt text) and per MCP call. Spans carry
  `user.id` and `vendorgate.request_id`; logs carry `trace_id`/`span_id`.
- Agents report LLM usage beside their findings; the orchestrator keeps it
  per step in graph state (`usage`) and prices it from `llm_prices`.
- Metrics (review and agent latency, tokens, cost, failed steps, dropped
  findings) go through the collector to Prometheus, which evaluates the SLO
  alerts.
- One MLflow run per review: cost, tokens and duration per step, with
  model, prompt, graph version, tier and decision tags.

## Failure handling

- Process stopped mid-run → the run continues from its last checkpoint at the
  next start-up; stopped before the first checkpoint → `failed`, resubmit.
- Unexpected error inside a run → request `failed` with the error type and
  message in its audit trail; nothing is retried automatically.
- Specialist timeout, error or unusable payload → recorded in `failures`;
  the request continues and is flagged for manual review. The A2A client
  retries transient errors (timeout, network, 5xx) once; a failed task or a
  4xx is not retried. A review set to `disabled` fails the same way.
- Request parsing failure → recorded in `failures`; the reviews still run on
  the structured request.
- Decisions are validated before resuming (`runner.submit_decision`):
  LangGraph keeps a resume value with the checkpoint, so a bad value would be
  replayed. The `approval` node checks again as defence in depth.
- Prompt injection in vendor documents is treated as data. Scores come from
  structured findings + rules, so injected text cannot set the tier directly.
