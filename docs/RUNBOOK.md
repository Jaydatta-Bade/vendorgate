# Runbook

How to operate VendorGate: back it up, rotate its keys, and unstick a
request. Commands assume the Compose setup from the README, run from the
repository root with `.env` loaded (`set -a; . ./.env; set +a`). In a real
deployment, replace `docker compose exec postgres` with your database host
and the `.dev/` key files with your secret store.

## What holds state

| Store | Contents | Losing it means |
|---|---|---|
| Postgres `vendorgate` database: `requests`, `decisions`, `audit_events` | Every request, its status, the decision with score and versions, the append-only audit trail | Losing the record of who approved what. Back it up. |
| Same database, LangGraph `checkpoint*` tables | Paused and running reviews, with the redacted document text and findings | Waiting approvals can't be resumed; findings disappear from the UI |
| Postgres `mlflow` database and the `mlartifacts` volume | Cost and latency runs, eval runs | History only; nothing in the review flow reads it |
| `.dev/` (or your secret store) | The signing keys for caller tokens and for delegated agent tokens | Tokens can't be issued or verified until new keys are in place |
| Postgres `anchorag` database | AnchorAG's index of `data/policies/` (the `vendorgate-policies` collection) | Policy reviews fail until `make ingest-policies` is re-run; nothing else is lost, since the policies are in the repository |

## Back up and restore Postgres

Requests, decisions, audit events and checkpoints live in one database, so
one dump is a consistent snapshot of all of them.

```bash
docker compose exec -T postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > vendorgate-$(date +%F).dump
```

To restore, stop the API and agents first (`Ctrl-C` on `make run`), so no run
writes while the data is replaced:

```bash
docker compose exec -T postgres dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB"
docker compose exec -T postgres createdb -U "$POSTGRES_USER" "$POSTGRES_DB"
docker compose exec -T postgres pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner < vendorgate-2026-11-18.dump
make migrate   # no-op for a dump of the same version; upgrades an older one
make run
```

On start-up the worker resumes every request that was `running` or
`deciding` in the snapshot. Requests `awaiting_decision` wait for an approver
as before.

The dump contains document text for requests within the retention period.
Store it as you would the contracts themselves, and run `make purge` after a
restore so text past retention is not brought back.

## Rotate signing keys

Two key pairs, both RS256:

- **Caller tokens** (`jwt_*` settings). The API verifies with
  `VENDORGATE_JWT_PUBLIC_KEY_PATH`. In production this is your identity
  provider's key and rotates on its schedule.
- **Delegated agent tokens** (`service_*` settings). The orchestrator signs
  with `VENDORGATE_SERVICE_SIGNING_KEY_PATH`; each agent verifies with
  `VENDORGATE_SERVICE_PUBLIC_KEY_PATH`. These tokens live for minutes.

Locally, `uv run vendorgate dev-keys --force` writes new pairs for both.
Restart the API and the agents together so they load the new keys. Caller
tokens signed with the old key stop working at once, so users need new
ones (`make dev-token`). Agent tokens are minted per call, so an in-flight
review whose next agent call happens after the restart simply gets a token
from the new key.

To rotate without that cut-over, the verifier needs to accept both keys for
a token lifetime. VendorGate reads one key per role today, so that is a code
change, not a configuration one.

## A request is stuck

Find it first:

```bash
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "SELECT request_id, status, graph_version, updated_at FROM requests
   WHERE status <> 'decided' ORDER BY updated_at;"
docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "SELECT event_type, actor, payload, created_at FROM audit_events
   WHERE request_id = '<id>' ORDER BY event_id;"
```

| Status | What it means | What to do |
|---|---|---|
| `running` for longer than `review_timeout_s` | The process stopped mid-review, or a review is hung | Restart the API: `recover` resumes it from its last finished step. If it is still running, check the agent logs and its trace in Jaeger (search by `vendorgate.request_id`). |
| `deciding` | A decision was being written when the process stopped | Restart the API; `recover` finishes the decision. |
| `awaiting_decision` for days | Nobody has decided | Send an approver the link `http://<host>:8000/#/requests/<id>`. Approvals have no timeout by design. |
| `awaiting_decision`, resume refused with 409 "graph version" | The request was paused by a graph version this release can no longer resume (ADR-0011) | Redeploy a release whose `RESUMABLE_GRAPH_VERSIONS` includes it, decide it, then upgrade. Otherwise re-run it (below). |
| `failed` | The run raised; the reason is in the `run_failed` audit event | Fix the cause, then re-run it (below). |

A single review step that fails (an agent timeout, say) does not fail the
request. The request reaches `awaiting_decision` with that step listed under
failures and a `manual_review` recommendation, and the approver checks that
part by hand.

## Re-run a failed review

Runs are not replayed in place. The audit trail of a failed run stays as it
happened. Submit the request again as a new request, with the same
documents and a new `Idempotency-Key` (the UI creates one per submission),
and note the old request id in the approver's comment.

If many reviews fail at once, check the dependencies before re-submitting:

```bash
curl -s localhost:8000/readyz                    # database
curl -s localhost:8101/healthz                   # agents: 8101, 8102, 8103
docker compose ps clauselens anchorag           # ClauseLens and AnchorAG (health in STATUS)
```

Prometheus alerts (`docs/OBSERVABILITY.md`) name the failing step: a burst
of `policy_review` failures usually means AnchorAG is down or overloaded
(lower `VENDORGATE_POLICY_SEARCH_CONCURRENCY` or raise
`VENDORGATE_POLICY_SEARCH_TIMEOUT_S`). Contract failures usually mean
ClauseLens is down, and failures in every step usually mean the LLM
provider or its API key.

## Turn an agent off

Set its review to disabled and restart the API, for example
`VENDORGATE_POLICY_REVIEW_MODE=disabled`. Its review is then recorded as
failed on every request, so every request goes to manual review with that
gap named. Nothing is approved on a partial review.

## Delete document text

`make purge` deletes the checkpoints (document text and findings) of
requests finished (decided or failed) more than `VENDORGATE_CONTRACT_RETENTION_DAYS` ago. The
request, its decision, score and audit events remain. Run it daily from cron
or a scheduled job.
