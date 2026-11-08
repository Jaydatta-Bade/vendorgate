# ADR-0001: Multi-agent only for specialist reviews

- Status: Accepted
- Date: 2026-11-08

## Context

Vendor review needs three independent judgments: contract risk, policy and
security fit, and EU AI Act classification. The rest of the flow (validation,
scoring, approval, recording) is procedural.

## Decision

Only the three specialist reviews are agents, each a separate A2A service.
Everything else is graph nodes with plain code or a single structured LLM call.

An agent is justified when it needs its own tools, its own prompts and evals,
could be owned by a different team, and benefits from running in parallel.

## Alternatives considered

- **One agent with all tools.** Simpler to start, but prompts and tool sets
  conflict, evals blur together, and ownership is unclear.
- **Agents for every step (supervisor + workers).** More LLM calls, higher
  cost and latency, and less predictable behaviour for steps that don't need
  judgment.

## Consequences

- Each specialist can be evaluated, versioned and deployed independently.
- Network hops add latency; mitigated by running reviews in parallel.
- Need A2A contracts and failure handling between services.
