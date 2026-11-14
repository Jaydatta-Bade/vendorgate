# ADR-0012: API execution model: admission record, background runs, audit-log progress

- Status: Accepted
- Date: 2026-11-14

## Context

A review takes minutes (three specialist agents, one LLM parse), then waits
for a human. Phase 3 adds the HTTP API and must make that flow durable:
survive restarts, refuse double decisions, and show progress.

## Decision

- **Admission record.** `POST /v1/requests` inserts a `requests` row, then
  starts the run and returns `202 Accepted`. LangGraph has no record of a
  thread until its first checkpoint, so the row is what proves a request
  was accepted.
- **Background runs.** `ReviewWorker` drives each thread as an asyncio task
  with `durability="sync"`, so every finished step is checkpointed before
  the next starts. Concurrency is capped (`max_concurrent_reviews`). On
  shutdown it waits `shutdown_grace_s`, then cancels; at start-up it
  resumes requests still `running` or `deciding` from their last checkpoint.
  A request stopped before its first checkpoint is marked `failed` (its
  text was never stored outside the graph) and must be resubmitted.
- **Status as a guarded state machine.** `running → awaiting_decision →
  deciding → decided`, or `→ failed`. Every change is a conditional
  `UPDATE ... WHERE status = ...`. A decision first claims the request
  (`awaiting_decision → deciding`), so of two concurrent decisions exactly
  one proceeds and the other gets 409.
- **Audit log as the event log.** `audit_events` is append-only (a trigger
  refuses UPDATE, DELETE and TRUNCATE). The decision, its audit row and the
  final status are written in one transaction by `act`; insert-if-absent
  makes a replayed `act` harmless. The same table records each finished step,
  and `GET /v1/requests/{id}/events` streams it as Server-Sent Events,
  resumable with `Last-Event-ID`.
- **Documents only in checkpoints.** No table holds contract or security
  text. Retention (`make purge`) deletes a finished request's checkpoint
  thread after `contract_retention_days`; the request, decision (with score
  and versions) and audit rows remain.
- **One pool.** The store and `AsyncPostgresSaver` share one psycopg pool.
  Checkpoint tables are created by `make migrate`, not at app start.

## Alternatives considered

- **Synchronous `POST` that waits for the pause.** Simple, but ties a
  minutes-long run to one HTTP connection.
- **A job queue (Celery, arq).** Another service to run for what a single
  process handles at this scale.
- **Progress over LISTEN/NOTIFY or an in-memory broker.** Faster than
  polling, but an in-memory broker loses events on restart; polling the
  audit table every 0.5 s is durable and enough here.
- **Checkpoint version as the concurrency guard.** Works inside LangGraph,
  but a status claim also covers the window before the resume starts.

## Consequences

- **Single instance.** Start-up recovery resumes every unfinished run, so
  two replicas must not share a database until runs are leased (for example
  `SELECT ... FOR UPDATE SKIP LOCKED` with a heartbeat). Deployment is one
  instance until then.
- The audit table grows with every step; partitioning or archiving is left
  until volume needs it.
- After purge, `GET /v1/requests/{id}` still returns the score and decision
  but no findings, since findings quote the documents.
