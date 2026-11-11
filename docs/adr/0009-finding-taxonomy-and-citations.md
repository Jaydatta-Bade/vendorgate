# ADR-0009: Closed finding taxonomy and mandatory citations

- Status: Accepted
- Date: 2026-11-11

## Context

ADR-0002 makes scoring a set of pure rules over structured findings. Those
rules can only be deterministic and testable if the fields they match on have
a fixed set of values. Findings also come from LLM agents that read untrusted
vendor documents (ADR-0007), so a finding the rules act on must point at
evidence a human or a verifier can check.

## Decision

- `FindingCategory`, `Severity`, `ReviewKind`, `AIRiskLevel` and the other
  domain vocabularies are `StrEnum`s in `vendorgate.domain.enums`. An agent
  that returns a value outside them fails schema validation.
- Every `ReviewFinding` carries a `Citation`:
  - contract, security summary, request and policy citations need a verbatim
    quote;
  - contract citations may add character offsets, which ClauseLens can
    verify;
  - framework citations may omit the quote, because the packs are paraphrased
    and the criterion id is the evidence.
- AI governance findings must name their framework; other findings must not.
- All domain models are frozen and reject unknown fields.
- The AI Governance agent returns exactly one `FrameworkResult` per
  framework, plus a single EU AI Act `ai_risk_level` for the whole assessment.

## Alternatives considered

- **Free-text categories.** Easier for agents, but rules would need fuzzy
  matching and a renamed category would silently stop a rule from firing.
- **Citations optional, enforced later.** Keeps the model simpler, but makes
  "a finding without a citation is dropped" a convention rather than a
  guarantee.

## Consequences

- Adding a category is a contract change: update the enum, the rules, the
  agent prompts and the eval cases together.
- Agents must be prompted with the taxonomy and their output validated
  against it; malformed output is a review failure, not a guess.
- Quotes are capped at 2,000 characters to bound state size and prompt cost.
