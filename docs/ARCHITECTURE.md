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
 │ → score (rules) → route → approval (interrupt) → act │
 └───┬──────────────────┬──────────────────┬───────────┘
     │ A2A              │ A2A              │ A2A
┌────▼────────────┐ ┌───▼──────────────┐ ┌─▼─────────────────┐
│ Contract Risk   │ │ Policy & Security│ │ AI Governance     │
│ :8101           │ │ :8102            │ │ :8103             │
│ └ MCP:ClauseLens│ │ └ MCP:AnchorAG   │ │ └ framework packs │
└─────────────────┘ └──────────────────┘ └───────────────────┘

 Postgres (checkpoints, records) · MLflow · OTel collector → Jaeger
```

| Component | Agent or code | Responsibility |
|---|---|---|
| `intake` | code | Validate input, attach caller identity |
| `parse_request` | 1 LLM call | Structured extraction: vendor, intended use, data categories, users |
| Contract Risk | agent (A2A) | Clause-level risk via ClauseLens tools |
| Policy & Security | agent (A2A) | Agentic RAG over internal policies; cited gaps |
| AI Governance | agent (A2A) | Intended use against EU AI Act, NIST AI RMF and ISO/IEC 42001 packs (ADR-0006) |
| `aggregate` | code | Merge findings; mark missing reviews |
| `score` | code | Deterministic rules → `RiskTier` (see ADR-0002) |
| `approval` | HITL | `interrupt()`; approver resumes via API |
| `act` | code | Record decision, emit event. Never runs unapproved |

## Graph

```mermaid
flowchart TD
    START([START]) --> intake
    intake --> parse_request
    parse_request -- "Send" --> contract_review
    parse_request -- "Send" --> policy_review
    parse_request -- "Send" --> ai_governance_review
    contract_review --> aggregate
    policy_review --> aggregate
    ai_governance_review --> aggregate
    aggregate --> score
    score -. "blocked → reject" .-> approval
    score -. "review failed → manual review" .-> approval
    score -. "low / medium / high" .-> approval
    approval -- "interrupt() / Command(resume)" --> act
    act --> END([END])
```

- The graph is a DAG: there are no cycles. Specialist retries live inside the
  `SpecialistClient`, not as graph edges.
- `parse_request` fans out with `Send`; the three review branches run in
  parallel and fan back in at `aggregate`.
- `approval` pauses the run. The checkpoint is persisted (ADR-0003) and a
  later `Command(resume=...)` continues the same thread, possibly days later
  and after a restart.
- A test in Phase 2 compares this diagram with
  `graph.get_graph().draw_mermaid()` so the two cannot drift.

## Graph state

```python
class ReviewState(TypedDict):
    request_id: str
    caller: Caller  # sub, roles; set at intake
    request: VendorRequest
    parsed: ParsedRequest | None
    findings: Annotated[list[ReviewFinding], operator.add]  # parallel merge
    failed_reviews: Annotated[list[str], operator.add]
    score: RiskScore | None
    decision: Decision | None
```

Parallel review branches only append to `findings` / `failed_reviews`;
the reducer makes ordering irrelevant.

## Routing

| Score | Path |
|---|---|
| `blocked` (prohibited AI use, hard policy violation) | reject recommendation → approval |
| any review failed | `needs_manual_review` → approval |
| `low` / `medium` / `high` | approval with recommendation |

Every path ends at a human. Nothing is auto-approved.

## Protocols: A2A for agents, MCP for tools

See ADR-0008.

```
Orchestrator ──A2A──▶ Contract Risk ──────MCP──▶ ClauseLens (local container)
             ──A2A──▶ Policy & Security ──MCP──▶ AnchorAG (collection: vendorgate-policies)
             ──A2A──▶ AI Governance (framework packs are local data)
```

- **A2A** delegates a whole review to an agent with its own LLM loop, prompts,
  evals and owner.
- **MCP** exposes deterministic tools to an agent. ClauseLens and AnchorAG are
  tools, not agents: the specialist does the reasoning and needs the raw
  evidence to cite.

## Data sources

- **Contracts** arrive with each request (text, PDF or URL). The orchestrator
  extracts text (PDF parsing off the event loop), stores it with the request,
  and passes it to the Contract Risk agent. ClauseLens segments and verifies
  spans in memory and retains nothing. Stored contracts follow a retention
  period and purge job (Phase 3).
- **Policies** are company documents in `data/policies/`, ingested once into
  AnchorAG's `vendorgate-policies` collection and retrieved through its MCP
  `search` tool.
- **Framework packs** live in `data/frameworks/` and are versioned with the
  code.

## Contracts

- **Domain models** — `vendorgate.domain` defines every shape that crosses a
  boundary: `VendorRequest`, cited `ReviewFinding`s, `ContractReview`,
  `PolicyReview`, `AIGovernanceAssessment`, `RiskScore` and `Decision`.
  Models are frozen, reject unknown fields, and use closed enums (ADR-0009).
- **Orchestrator API** — `POST /requests`, `GET /requests/{id}`,
  `GET /requests/{id}/events` (SSE), `POST /requests/{id}/decision`.
- **A2A** — each specialist publishes an agent card at
  `/.well-known/agent.json` with one skill; input is a JSON part with the
  parsed request; output is a `ReviewFinding` list as a data part. Streaming
  over SSE for progress.
- **MCP** — ClauseLens (`segment_clauses`, `verify_spans`, risk taxonomy
  resources) and AnchorAG (`search`) consumed as tool servers.

## Identity

Inbound JWT → `Caller` in a `ContextVar` and in graph state → forwarded as a
bearer/header on every A2A and MCP call. Approval requires the `approver`
role and `caller.sub != request.requester`. See ADR-0004.

## Guardrails

Controls are enforced in code, not prompts. See ADR-0007 for the full table.

- PII is redacted before any LLM call and never logged.
- Vendor documents are untrusted data: fenced in prompts, scanned for
  injection attempts, and unable to set the tier because scoring is rules-only.
- Every agent output is schema-validated; findings without a verified citation
  are dropped and counted.
- Each agent has a tool allowlist, timeouts and a per-request budget.

## Observability

- One OTel trace per request across all services; span per graph node,
  per A2A call, per MCP tool call. Attributes: request id, user id, agent,
  model, tokens.
- One MLflow run per request: tokens and cost per agent per turn, latency,
  model and prompt version tags.
- Cost = tokens × price table from config.

## Failure handling

- Specialist timeout or error → one retry → recorded in `failed_reviews`;
  the request continues and is flagged for manual review.
- Prompt injection in vendor documents is treated as data. Scores come from
  structured findings + rules, so injected text cannot set the tier directly.
