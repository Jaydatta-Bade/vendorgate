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
fit (agentic RAG via the AnchorRAG MCP server), and EU AI Act risk
classification. Deterministic rules turn their findings into a risk tier,
and an approver accepts or rejects through a human-in-the-loop checkpoint.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and the decision records
in [`docs/adr/`](docs/adr/).

## What is an agent, and what deliberately isn't

| Step | Implementation | Why |
|---|---|---|
| Contract review | Agent (A2A) | Own tools, prompts and evals |
| Policy & security check | Agent (A2A) | Agentic RAG with citations |
| AI Act classification | Agent (A2A) | Separate domain and eval set |
| Request parsing | Single LLM call | Structured output is enough |
| Risk score | Deterministic rules | Auditable, injection-resistant |
| Approval | Human-in-the-loop | Consequential decision |
| Recording the decision | Deterministic | Never autonomous |

## Results

_Eval accuracy, cost per request and p50/p95 latency will be published here
after Phase 7._

## Running locally

_Instructions land with Phase 0._

## License

MIT
