# Architecture decision records

One file per decision that is not obvious from the code. A decision is
never edited away: a later ADR amends or supersedes it, and the earlier one
says so in its status. New ones start from [`0000-template.md`](0000-template.md).

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-multi-agent-only-for-specialist-reviews.md) | Multi-agent only for specialist reviews | Accepted |
| [0002](0002-deterministic-risk-scoring.md) | Deterministic risk scoring | Accepted; recommendation for the `high` tier amended by ADR-0018 |
| [0003](0003-postgres-checkpointer-for-hitl.md) | Postgres checkpointer for human-in-the-loop | Accepted |
| [0004](0004-identity-propagation.md) | Propagate caller identity to every hop | Accepted (token formats and where the caller lives: ADR-0013) |
| [0005](0005-python-3-14.md) | Target Python 3.14 | Accepted |
| [0006](0006-ai-governance-agent.md) | Generalize the AI Act classifier into an AI Governance agent | Accepted |
| [0007](0007-guardrails-and-security-baseline.md) | Guardrails and security baseline | Accepted |
| [0008](0008-mcp-for-tools-a2a-for-agents.md) | MCP for tools, A2A for agents | Accepted |
| [0009](0009-finding-taxonomy-and-citations.md) | Closed finding taxonomy and mandatory citations | Accepted |
| [0010](0010-llm-access-and-routing.md) | LLM access through the Anthropic SDK, and routing as data | Accepted |
| [0011](0011-graph-state-versioning.md) | Versioning graph state for approvals that wait across deploys | Accepted |
| [0012](0012-api-execution-model.md) | API execution model: admission record, background runs, audit-log progress | Accepted |
| [0013](0013-tokens-and-delegation.md) | Caller tokens in, delegated per-agent tokens out | Accepted |
| [0014](0014-agent-runtime.md) | Agent runtime: fixed workflows over A2A, budgets, and per-review modes | Accepted |
| [0015](0015-policy-evidence.md) | Policy evidence: retrieval only, a relevance floor, checked quotes | Accepted |
| [0016](0016-observability.md) | Observability: OpenTelemetry end to end, MLflow per review, Prometheus for SLOs | Accepted |
| [0017](0017-evals.md) | Evals: MLflow GenAI harness, labelled one-fact variants, and hard spending caps | Accepted |
| [0018](0018-high-tier-manual-review.md) | A high tier is recommended for manual review, not approval | Accepted |
| [0019](0019-document-urls-ssrf.md) | Documents by URL, fetched under SSRF rules | Accepted |
| [0020](0020-web-ui.md) | A small React + TypeScript UI, built by Vite and served by the API | Accepted |
| [0021](0021-anchorag-container.md) | AnchorAG as a container with small CPU models | Accepted |
