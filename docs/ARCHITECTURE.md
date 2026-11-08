# Architecture

## Problem

A team wants to buy a new SaaS or AI tool. Legal reviews the contract,
security checks it against policy, compliance asks whether it falls under the
EU AI Act. Today that's weeks of email. VendorGate runs the first-pass review
in parallel and hands a human a scored, cited summary to approve or reject.

## Components

```
 Requester (API / chat, JWT)
        │
 ┌──────▼──────────────────────────────────────────────┐
 │ Orchestrator  (FastAPI + LangGraph, :8000)           │
 │ intake → parse_request → fan-out → aggregate         │
 │ → score (rules) → route → approval (interrupt) → act │
 └───┬──────────────────┬──────────────────┬───────────┘
     │ A2A              │ A2A              │ A2A
┌────▼────────────┐ ┌───▼──────────────┐ ┌─▼─────────────────┐
│ Contract Risk   │ │ Policy & Security│ │ AI Act Classifier │
│ :8101           │ │ :8102            │ │ :8103             │
│ └ ClauseLens MCP│ │ └ AnchorRAG MCP  │ │                   │
└─────────────────┘ └──────────────────┘ └───────────────────┘

 Postgres (checkpoints, records) · MLflow · OTel collector → Jaeger
```

| Component | Agent or code | Responsibility |
|---|---|---|
| `intake` | code | Validate input, attach caller identity |
| `parse_request` | 1 LLM call | Structured extraction: vendor, intended use, data categories, users |
| Contract Risk | agent (A2A) | Clause-level risk via ClauseLens tools |
| Policy & Security | agent (A2A) | Agentic RAG over internal policies; cited gaps |
| AI Act Classifier | agent (A2A) | Risk class of the intended use with article references |
| `aggregate` | code | Merge findings; mark missing reviews |
| `score` | code | Deterministic rules → `RiskTier` (see ADR-0002) |
| `approval` | HITL | `interrupt()`; approver resumes via API |
| `act` | code | Record decision, emit event. Never runs unapproved |

## Graph state

```python
class ReviewState(TypedDict):
    request_id: str
    caller: Caller                      # sub, roles; set at intake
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

## Contracts

- **Orchestrator API** — `POST /requests`, `GET /requests/{id}`,
  `GET /requests/{id}/events` (SSE), `POST /requests/{id}/decision`.
- **A2A** — each specialist publishes an agent card at
  `/.well-known/agent.json` with one skill; input is a JSON part with the
  parsed request; output is a `ReviewFinding` list as a data part. Streaming
  over SSE for progress.
- **MCP** — ClauseLens (`segment_clauses`, risk taxonomy, span verification)
  and AnchorRAG (`search`) consumed as tool servers.

## Identity

Inbound JWT → `Caller` in a `ContextVar` and in graph state → forwarded as a
bearer/header on every A2A and MCP call. Approval requires the `approver`
role and `caller.sub != request.requester`. See ADR-0004.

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
