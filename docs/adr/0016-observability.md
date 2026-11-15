# ADR-0016: Observability: OpenTelemetry end to end, MLflow per review, Prometheus for SLOs

- Status: Accepted
- Date: 2026-11-15

## Context

A review crosses four processes (orchestrator and three agents), two MCP
servers and up to eight LLM calls. Phase 6 must show one connected trace per
request, cost per request, latency per agent, and SLOs with alerts. Several
libraries already emit OpenTelemetry: the Anthropic SDK (2.8) traces each API
call, the MCP SDK traces each JSON-RPC message and puts the trace context in
the request's `_meta` (SEP-414), and a2a-sdk traces its request handling.

## Decision

- **OpenTelemetry everywhere, OTLP to the collector.** Each process sets up
  a tracer and meter provider with its own `service.name`. FastAPI and httpx
  are auto-instrumented (orchestrator → agents), plus psycopg. VendorGate
  adds spans only where nothing else does: the worker's `review` run, one
  span per graph node (LangGraph has no OpenTelemetry support), the agent's
  `review`, and `mcp <tool>` around each MCP session.
- **No prompt text in telemetry, and no trace context to Anthropic.** The
  Anthropic client is built with `content_mode: metadata_only` and
  `propagation: False`, so environment variables cannot switch content
  capture on. Spans hold models and token counts only.
- **`user.id`, not `enduser.id`.** `enduser.id` is deprecated in the
  semantic conventions. The caller's `sub` goes on the API and agent request
  spans and on the `review` spans; never on metrics.
- **Cost from usage, priced in config.** Agents return
  `{"usage": {model, llm_calls, input_tokens, output_tokens}}` beside their
  findings; the orchestrator adds the step and measured duration and keeps a
  `usage` list in graph state (`GRAPH_VERSION` 3; versions 1 and 2 still
  resume at approval). `common/cost.py` prices it from `llm_prices`; an
  unpriced model has no cost rather than zero, and is counted.
- **MLflow: one run per review**, logged by the worker when the run pauses
  for approval or fails, found again by a `vendorgate.request_id` tag so a
  resumed run is not logged twice. The decision is added as a tag.
- **Prometheus for metrics and SLO alerts.** The collector exposes metrics
  to a Prometheus container that loads the alert rules, so the rules are
  evaluated, not just written down. No Alertmanager or Grafana locally.
- **Best-effort.** Exporters batch in the background; MLflow calls run in a
  thread with one retry and a 10 s timeout, and failures are warnings.
  Telemetry never fails or delays a review's result.

## Alternatives considered

- **MLflow tracing as the trace store.** It would hold LLM spans well but
  not the HTTP, A2A, database and MCP spans; Jaeger takes all of them.
- **LangSmith or LangGraph callbacks for node tracing.** A second tracing
  system and an external service; a small wrapper gives OpenTelemetry spans.
- **Our own LLM spans.** The SDK's spans already follow the GenAI
  conventions; wrapping them again would duplicate every call.
- **A `traceparent` header on MCP calls.** The MCP SDK already propagates
  the context in `_meta`, which is what MCP servers read.
- **Example alert rules without Prometheus.** Cheaper, but untested rules
  rot; one container keeps them honest (`promtool check rules` passes).

## Consequences

- One trace per review in Jaeger; the decision is a second trace linked by
  `vendorgate.request_id`. ClauseLens and AnchorAG would join the trace
  only once they export spans themselves.
- Cost is a lower bound when an agent fails, since a failed task returns no
  usage. List prices go stale; they live in config and must be reviewed when
  a model changes, and `UnpricedModelInUse` catches a new model.
- Tests turn exporters and MLflow off and use in-memory span and metric
  readers; the provider is process-global, so test assertions filter on
  their own spans and attribute values.
- More moving parts in `make up` (Prometheus), and a heavier dependency set
  (`mlflow-skinny`, OpenTelemetry SDK and instrumentations).
