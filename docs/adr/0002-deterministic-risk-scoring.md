# ADR-0002: Deterministic risk scoring

- Status: Accepted; recommendation for the `high` tier amended by ADR-0018
- Date: 2026-11-08

## Context

The risk tier drives what an approver sees and recommends. It must be
explainable, auditable and stable across model upgrades, and it must not be
movable by text inside vendor documents.

## Decision

Agents return structured findings (category, severity, evidence, citation).
`orchestrator/rules.py` maps findings to a `RiskTier` with pure functions. No
LLM decides the tier.

## Alternatives considered

- **LLM produces the final score.** Flexible, but not reproducible, hard to
  audit, and exposed to prompt injection from contract text.

## Consequences

- Rules are unit tested to full branch coverage.
- Changing risk appetite is a code change with review, not a prompt tweak.
- Edge cases the rules don't cover fall back to `needs_manual_review`.
