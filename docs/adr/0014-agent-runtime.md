# ADR-0014: Agent runtime: fixed workflows over A2A, budgets, and per-review modes

- Status: Accepted
- Date: 2026-11-15

## Context

Phase 5 turns the three stubbed reviews into agents served over A2A
(ADR-0001, ADR-0008). Each agent calls an LLM, so each needs limits, a
failure path that never looks like a pass, and a way to roll out one agent
at a time. a2a-sdk 1.x changed its API and wire types since the plan was
written (protobuf types, `/.well-known/agent-card.json`).

## Decision

- **Fixed workflows, not open loops.** Each agent runs a short, fixed
  sequence of steps with one or a few structured LLM calls. The model judges
  content; code decides structure. For AI Governance the model names which
  pack criteria are at issue and why; severity, category and citation come
  from the pack, unknown criterion ids are dropped, and the EU risk class is
  never lower than a classification criterion the model flagged.
- **One server shape.** `agents/common` builds every agent: an agent card
  with a bearer security scheme, a JSON-RPC endpoint (`a2a-sdk` 1.3,
  non-streaming), `/healthz`, and middleware that requires a delegated token
  for this agent (ADR-0013). A `ReviewTask` arrives as a data part; the
  result returns as a data artifact on a completed task.
- **Budgets.** Per review: a deadline (`agent_time_limit_s`), a cap on LLM
  calls and on output tokens. Exceeding any fails the task with a reason;
  partial results are never returned.
- **Failure is visible.** A failed task, a 4xx, or an agent still
  unreachable after one retry becomes `SpecialistError`. The orchestrator
  records the step as failed and the rules send the request to manual
  review (ADR-0002). Only transient errors are retried (timeout, network
  error, 5xx), once, after a short back-off.
- **Per-review modes.** `*_review_mode` is `stub`, `a2a` or `disabled`.
  Reviews switch to `a2a` as their agent lands (5a governance, 5b contract,
  5c policy). `disabled` is the kill switch: the review is recorded as
  failed. Stubbed reviews are logged at start-up.
- **One image.** A multi-stage uv Dockerfile runs every service as a
  non-root user; the command picks the service. CI builds it, fails on
  fixable high or critical vulnerabilities (Trivy, installed from a
  checksummed release), and publishes a CycloneDX SBOM.

## Alternatives considered

- **Agentic tool-use loops** where the model picks the next step. More
  flexible, but harder to bound, test and explain; nothing in these reviews
  needs open-ended planning.
- **Streaming (SSE) from agents.** Reviews take seconds; the orchestrator
  already streams its own progress. Can be added per agent later.
- **Retrying inside the review node.** The client is the only place that
  can tell transient transport errors from a failed review.

## Consequences

- Each agent's prompt and output schema are versioned files and models;
  evals (Phase 7) score them per agent.
- An attempt's timeout is the agent's limit plus slack; with the default
  120 s review timeout, a retry after a full timeout does not fit, so the
  retry mainly covers connection errors and quick 5xx answers.
- Agents keep finished tasks in memory (`InMemoryTaskStore`); acceptable for
  short-lived local services, to revisit before long-running deployments.
