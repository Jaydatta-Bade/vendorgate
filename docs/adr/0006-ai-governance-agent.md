# ADR-0006: Generalize the AI Act classifier into an AI Governance agent

- Status: Accepted
- Date: 2026-11-08
- Amends: ADR-0001 (renames the third specialist; the multi-agent boundary is unchanged)

## Context

The third specialist was scoped to EU AI Act risk classification. That is
correct for EU buyers but too narrow for a general vendor-intake tool: US
organisations work from the NIST AI RMF, and many procurement teams ask
whether a vendor runs an ISO/IEC 42001 AI management system.

## Decision

Replace the AI Act Classifier with an **AI Governance** agent (A2A, port 8103)
that assesses an intended use against a set of **framework packs**:

- EU AI Act: legal risk class (prohibited / high / limited / minimal / not AI)
  with article references.
- NIST AI RMF: gaps against Govern / Map / Measure / Manage.
- ISO/IEC 42001: control coverage and whether the vendor is certified.

Packs are data (`data/frameworks/*.yaml`): criteria, references and the
severity each criterion maps to. The agent returns one
`AIGovernanceAssessment` with a `FrameworkResult` per pack. Turning results
into a risk tier stays in deterministic rules (ADR-0002), e.g. an EU
`prohibited` result always yields `blocked`.

Each agent, and VendorGate itself, gets a governance document under
`docs/governance/` covering intended use, its own classification under each
framework, and its guardrails.

## Alternatives considered

- **Keep EU-only.** Simpler, but the product reads as EU-specific.
- **One agent per framework.** Three more services with overlapping inputs;
  ADR-0001's bar for a separate agent (own tools, own owner) is not met.
- **Frameworks in prompts only.** Untestable and invisible to reviewers.

## Consequences

- Adding a framework means a pack, a rule and eval cases; no new service.
- Eval sets need per-framework expected results, not just one class.
- Framework texts are summarized and referenced, never reproduced wholesale.
