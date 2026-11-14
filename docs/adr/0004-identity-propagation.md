# ADR-0004: Propagate caller identity to every hop

- Status: Accepted (token formats and where the caller lives: ADR-0013)
- Date: 2026-11-08

## Context

Agents and tools act on behalf of a person. Authorization should be checked
against that person, not a shared service account.

## Decision

Validate the inbound JWT at the API, store the caller in a `ContextVar` and in
graph state, and forward it on every A2A and MCP call. Approval requires the
`approver` role and a different user from the requester.

## Alternatives considered

- **Service account for downstream calls.** Simpler, but every tool call runs
  with the widest permissions and the audit trail loses the human.

## Consequences

- Traces and MLflow runs carry the user id.
- Downstream services must validate or at least record the forwarded identity.
- Graph state stores identity explicitly so resumes after restart keep it.
