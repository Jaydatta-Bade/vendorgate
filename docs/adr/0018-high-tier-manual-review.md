# ADR-0018: A high tier is recommended for manual review, not approval

- Status: Accepted
- Date: 2026-11-18

## Context

Rules version 1 recommended *approve* for every tier below `blocked` unless
a step failed, an injection was suspected or the currency differed. The
Phase 7 evals showed what that means in practice: 17 of 60 golden reviews
scored `high` and still came out "approve". The approver decides either
way, but a recommendation that says "approve" next to a high-risk finding
invites rubber-stamping and contradicts the tier on the same screen.

## Decision

A `high` tier recommends `manual_review`, with the reason "High risk tier;
an approver must review the findings in full." `blocked` still recommends
reject; `low` and `medium` still recommend approve when nothing else needs
a person. `RULES_VERSION` becomes "2".

## Alternatives considered

- **Recommend reject for `high`.** Many high findings are negotiable
  (a liability cap, a hosting region); rejecting them by default would push
  approvers to override the system routinely.
- **Keep approve and rely on the tier colour.** Leaves the mismatch the
  evals found.

## Consequences

- Every high-tier request needs an approver to read the findings; the
  queue of manual reviews grows by the share of high-tier requests.
- The score stores `rules_version`, so approvals already waiting keep the
  recommendation they were given; no graph version change is needed.
- Eval labels accept `manual_review` wherever `high` is an acceptable tier.
