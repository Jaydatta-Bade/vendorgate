# ADR-0013: Caller tokens in, delegated per-agent tokens out

- Status: Accepted
- Date: 2026-11-14
- Refines: ADR-0004

## Context

ADR-0004 decided that every hop acts as the human. Phase 4 has to choose
the token formats, where the caller lives in code, and what reaches the
agents. Two facts shape the choice: a review can resume after a restart,
long after the user's token expired, and each agent should accept only
calls meant for it.

## Decision

- **Inbound.** The API accepts an RS256 JWT as a bearer token. `iss`, `aud`
  (`vendorgate-api`), `sub`, `iat` and `exp` are required, the algorithm is
  pinned to RS256, and clock leeway is 30 s. `roles` lists `requester`,
  `approver` or `admin`; unknown roles are ignored. The verification key is
  a PEM file from settings.
- **Requester and approver come from the token.** The API body no longer
  names either. Deciding needs `approver` and a `sub` different from the
  requester's. Reading needs to be the requester, an approver or an admin;
  anyone else gets 404, so request ids cannot be probed.
- **Where the caller lives.** The caller travels explicitly: as a function
  argument in the API and worker, and as `caller` in graph state (graph
  version 2), so a resumed run still knows whom it acts for. The only
  ambient copy is the `user_id` in structlog's context, for logs. This
  narrows ADR-0004's "ContextVar": explicit data is easier to test and
  cannot leak between asyncio tasks.
- **Outbound.** The orchestrator never forwards the user's token. For each
  agent call it mints a token signed with its own key: `sub` is the user,
  `act.sub` is `vendorgate-orchestrator` (the RFC 8693 actor claim), `aud`
  is that agent (`vendorgate-agent-contract`, ...), and it expires after
  five minutes. Agents verify it with the orchestrator's public key.
- **Local issuer.** `make dev-keys` creates the dev issuer and service key
  pairs in `.dev/` (gitignored, private keys mode 600); `make dev-token`
  signs caller tokens. `dev-token` refuses to run when `app_env` is `prod`.
- **Rate limits** per caller `sub` on submissions and decisions, in process
  memory (one instance, ADR-0012); 429 with `Retry-After`.

## Alternatives considered

- **Forward the user's token to agents.** Fails after a restart (expired),
  and any agent could replay it against the others.
- **A shared service account for agents.** Loses the human, which ADR-0004
  rejects.
- **Opaque session tokens checked against a table.** Needs a token service;
  JWTs let the agents verify offline.

## Consequences

- Keys are single PEM files: no JWKS and no rotation yet. A real identity
  provider is out of scope (PLAN); key rotation goes in the runbook (Phase 8).
- The API's request bodies changed (`requester`, `approver` removed) while
  there are no external clients.
- Idempotency keys are now unique per requester (migration 0003), so one
  user's retry can never return another user's request.
- Graph version 2 adds `caller`. Version-1 runs paused at approval still
  resume; version-1 runs stopped mid-review are failed for resubmission.
