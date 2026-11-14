# ADR-0011: Versioning graph state for approvals that wait across deploys

- Status: Accepted
- Date: 2026-11-14

## Context

A review pauses at `approval` and may wait days. A deploy in between can
change the graph's nodes or state shape. Resuming an old checkpoint with
new code that reads it differently would fail halfway, or worse, record a
decision based on state the new code misunderstands.

## Decision

- `intake` stores `GRAPH_VERSION` in state. The `requests` row records it too.
- Bump `GRAPH_VERSION` whenever state keys, their meaning, or node behaviour
  after `approval` change.
- `RESUMABLE_GRAPH_VERSIONS` lists the versions this release can finish.
  A release that bumps the version keeps the previous one in the set while
  its code still handles that state.
- `runner.decision_command` refuses to resume a run from any other version
  (`IncompatibleGraphVersionError`, HTTP 409 "Review must be restarted").
  The request stays `awaiting_decision`, and nothing is written to the
  checkpoint, so a later release can still resume it.

## Alternatives considered

- **Migrate checkpoints on deploy.** Rewrites serialized state in place;
  hard to test and to reverse.
- **Drain before deploying** (no deploy while approvals are pending).
  Unworkable when approvals wait days.
- **No check.** Fails unpredictably on the first incompatible resume.

## Consequences

- Every change to state or post-approval nodes needs a version decision in
  review: bump, and whether the old version stays resumable.
- Requests from a dropped version need a restart path; until the runbook
  (Phase 8) covers it, they are resubmitted.
- Tests cover both cases: an older version that is still listed resumes,
  a dropped one is refused and left untouched.
