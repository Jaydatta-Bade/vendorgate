# Observability

How to see what a review did, what it cost, and whether the service is
meeting its targets. Decisions are in ADR-0016.

| What | Where | Local URL |
|---|---|---|
| Traces | OTel collector → Jaeger | http://localhost:16686 |
| Metrics and SLO alerts | OTel collector → Prometheus | http://localhost:9090 (alerts at `/alerts`) |
| Cost, tokens and latency per review | MLflow, experiment `vendorgate-reviews` | http://localhost:5000 |
| Logs | stdout, JSON, with `trace_id` / `span_id` | `make run` output |

`make up` starts the collector, Jaeger, Prometheus and MLflow. Telemetry is
best-effort: a backend that is down never fails a review.

## Traces

One trace per review run, from the API request through the graph, each A2A
agent, its LLM calls and its MCP tool calls.

```
POST /v1/requests                          orchestrator (FastAPI), user.id
└─ review                                  worker; vendorgate.request_id, user.id
   ├─ node intake / parse_request / …      one span per graph node
   │  └─ anthropic.messages.create         Anthropic SDK; tokens, no prompt text
   └─ node policy_review
      └─ POST /                            httpx → the agent
         └─ POST /                         agent (FastAPI), user.id
            └─ review                      agent executor; llm_calls, output_tokens
               ├─ anthropic.messages.create
               └─ mcp search               agent's MCP call
                  └─ MCP send tools/call   MCP SDK; trace context in `_meta`
```

- The decision (`POST …/decision`) starts its own trace with the `approval`
  and `act` nodes; `vendorgate.request_id` links it to the review.
- `user.id` is the caller's `sub` (ADR-0013). `enduser.id` is deprecated in
  the semantic conventions, so VendorGate uses `user.id`.
- LLM spans carry model, token counts and stop reason, never prompt or reply
  text, and no trace context is sent to the Anthropic API.
- ClauseLens and AnchorAG receive the trace context in each MCP request's
  `_meta` (SEP-414); traces continue into them only if they export spans
  themselves, which they do not today.
- Sampling: `VENDORGATE_OTEL_TRACE_SAMPLE_RATIO` (default 1.0), parent-based.

To follow one request: copy `trace_id` from any of its log lines into Jaeger,
or search Jaeger for the tag `vendorgate.request_id=<id>`.

## Metrics

From the orchestrator's meter, exported every 15 s. Prometheus names are the
OTel names with dots replaced and unit suffixes added.

| Instrument | Prometheus | Attributes |
|---|---|---|
| `vendorgate.review.duration` (s) | `vendorgate_review_duration_seconds` | `outcome` (`awaiting_decision`, `failed`), `degraded` |
| `vendorgate.agent.duration` (s) | `vendorgate_agent_duration_seconds` | `review`, `outcome` (`ok`, `failed`) |
| `vendorgate.llm.tokens` | `vendorgate_llm_tokens_total` | `step`, `model`, `direction` |
| `vendorgate.llm.cost_usd` | `vendorgate_llm_cost_usd_total` | `step`, `model` |
| `vendorgate.llm.unpriced_steps` | `vendorgate_llm_unpriced_steps_total` | `step`, `model` |
| `vendorgate.review.failed_steps` | `vendorgate_review_failed_steps_total` | `step` |
| `vendorgate.findings.dropped` | `vendorgate_findings_dropped_total` | none |
| HTTP server metrics | `http_server_request_duration_seconds` | from FastAPI instrumentation |

Attributes are fixed, small sets; request and user ids stay out of metrics.
A review is `degraded` when any step failed, which sends it to manual review.

Useful queries:

```promql
# p50 / p95 time to the approval pause
histogram_quantile(0.95, sum by (le) (rate(vendorgate_review_duration_seconds_bucket{outcome="awaiting_decision"}[1h])))

# p95 latency per agent
histogram_quantile(0.95, sum by (le, review) (rate(vendorgate_agent_duration_seconds_bucket[1h])))

# average cost per review, and tokens per step
sum(rate(vendorgate_llm_cost_usd_total[1h])) / sum(rate(vendorgate_review_duration_seconds_count[1h]))
sum by (step, direction) (rate(vendorgate_llm_tokens_total[1h]))
```

## SLOs

Targets for a single-instance deployment, measured over 30 days. The alert
rules in `docker/prometheus/alerts.yml` page or open a ticket well before a
target is lost.

| SLO | Target | Alert |
|---|---|---|
| Review latency | 95% of reviews reach the approval pause within 60 s | `ReviewLatencySLOBreached` (p95 > 60 s for 15 min) |
| Review quality | under 2% of reviews have a failed step | `DegradedReviewRateHigh` (> 2% over 1 h) |
| Run failures | no run ends `failed` (it never reaches a human) | `ReviewRunsFailing` (any in 15 min) |
| Cost | average LLM cost per review at most USD 0.05 | `CostPerReviewHigh` (over 1 h) |
| Cost data | every model in use has a price | `UnpricedModelInUse` |

The cost target is a budget, set well above the measured cost (see the
README) so that a model or prompt change that multiplies cost is caught.
There is no Alertmanager locally; firing alerts show in Prometheus.

## Cost

`common/cost.py` prices each step's tokens from `VENDORGATE_LLM_PRICES`
(USD per million tokens, by model id). Defaults are Anthropic list prices for
prompts up to 100K tokens, which covers every VendorGate call. A model
without a price gets no cost, never zero, and `UnpricedModelInUse` fires.

Agents report their calls and tokens in a `usage` block beside their
findings; the orchestrator adds the step and its measured duration and keeps
them in graph state (`usage`). A review whose agent failed has no usage for
that agent, so its cost is a lower bound.

## MLflow

One run per review in the `vendorgate-reviews` experiment, created when the
review reaches the approval pause or fails:

- Metrics: `cost_usd`, `duration_s`, `llm_calls`, `input_tokens`,
  `output_tokens`, `failed_steps`, `dropped_findings`, and the same per step
  (`contract_review.output_tokens`, `policy_review.duration_s`, …).
- Tags: `vendorgate.request_id`, `vendorgate.tier`,
  `vendorgate.recommendation`, `vendorgate.outcome`, `vendorgate.llm_model`,
  `vendorgate.parse_prompt`, `vendorgate.graph_version`, and
  `vendorgate.decision` once an approver decides.

The runs table is the cost dashboard: add the `cost_usd`, `duration_s` and
per-step token columns, or chart them across runs. Logging is retried once
with a 10 s timeout (`MLFLOW_HTTP_REQUEST_*`) and gives up with a
`mlflow_log_failed` warning.

## Event loop

Blocking work (PDF parsing, Presidio, the MLflow client) runs in threads.
`tests/integration/test_telemetry.py` runs a PDF upload with real Presidio in
asyncio debug mode and fails if any callback holds the loop for 250 ms.
