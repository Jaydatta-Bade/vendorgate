# ADR-0003: Postgres checkpointer for human-in-the-loop

- Status: Accepted
- Date: 2026-11-08

## Context

Approvals can take hours or days. The process must survive restarts and
deploys between the interrupt and the resume.

## Decision

Use LangGraph's async Postgres checkpointer. The approval node calls
`interrupt()`; the API resumes the thread with `Command(resume=...)`.

## Alternatives considered

- **In-memory saver.** Loses pending approvals on restart.
- **Custom state table.** Reinvents what the checkpointer already does.

## Consequences

- Pending approvals are durable and inspectable.
- The same pattern maps directly to HANA-persisted checkpoints on SAP BTP.
- Checkpoint tables are created by `make migrate` (`vendorgate setup-checkpoints`),
  not at app start. See ADR-0012 for how the API drives runs.
