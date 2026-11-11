# ADR-0007: Guardrails and security baseline

- Status: Accepted
- Date: 2026-11-08

## Context

VendorGate reads untrusted vendor documents, sends text to LLMs, calls tools
over the network and records consequential decisions. Prompts alone cannot
enforce safety; controls have to live in code, CI and data flow.

## Decision

Adopt these controls, each built in the phase that first needs it:

| Layer | Control | Phase |
|---|---|---|
| Repo / CI | ruff `S` (bandit) rules, gitleaks hook, `pip-audit`, Dependabot, actions pinned by SHA, read-only CI token | 0 |
| Logging | Redact secret-shaped keys and values; never log document bodies | 0 |
| Input | Size, type and PDF page limits; PII redacted with Presidio (spaCy `en_core_web_sm`) before any LLM call | 2 |
| Prompt injection | Vendor text fenced and labelled as untrusted data; a heuristic detector raises an `injection_suspected` finding; tiers come only from rules | 2, 7 |
| Output | Pydantic schema validation; ClauseLens span verification and AnchorAG grounding; uncited findings are dropped and counted | 2, 5 |
| Tools / agents | Per-agent tool allowlist, argument validation, timeouts, one retry, per-request step/token/cost budget | 5 |
| Identity | RS256 JWT, approver differs from requester, user identity plus a per-agent service token on every hop | 4, 5 |
| Evals | Adversarial set (injection, PII leakage, off-domain); scores must not move and PII must not leak | 7 |

## Alternatives considered

- **A guardrail framework (e.g. NeMo Guardrails, Guardrails AI).** Adds a
  runtime and DSL for checks that are a few explicit functions here, and
  hides behaviour a reviewer should be able to read.
- **Regex-only PII detection.** No heavy dependency, but misses names, which
  are the most common PII in vendor requests.

## Consequences

- Presidio and a spaCy model become runtime dependencies from Phase 2.
- Every guardrail needs a test that proves it blocks, not only that it runs.
- Dropped findings are visible in metrics so over-aggressive checks get noticed.
