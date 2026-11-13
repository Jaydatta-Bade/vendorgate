# ADR-0010: LLM access through the Anthropic SDK, and routing as data

- Status: Accepted
- Date: 2026-11-12

## Context

Phase 2 adds the orchestrator's one LLM call, `parse_request`, and the
route from scoring to approval. Three choices in the original plan did not
hold up against current libraries and models:

- The plan called for "temperature 0". Current Claude models reject
  sampling parameters with a 400 error.
- The provider was unspecified. LangChain's `init_chat_model` would add
  LangChain as a dependency for a single structured call.
- The plan described `route` as a conditional edge after `score`, but every
  outcome continues to the same `approval` node.

## Decision

- **SDK.** `parse_request` calls Claude through the official `anthropic` SDK
  (`messages.parse` with a Pydantic `output_format`), behind a small
  `RequestParser` protocol. The model, effort, token limit, timeout and
  prompt version come from settings; the model has no default in code.
- **No sampling parameters.** Repeatable outcomes come from schema
  validation and the deterministic rules (ADR-0002), not from sampling.
  Depth is set with `effort` (default `low`; this is extraction).
- **Failures, not guesses.** API errors, refusals, truncated output and
  schema violations raise `RequestParseError`. The node records a step
  failure, the reviews still run, and the rules route the request to manual
  review. There is no server-side model fallback: a human sees the gap
  instead.
- **Routing as data.** `score` writes `RiskScore.recommendation`
  (`approve` / `reject` / `manual_review`) and a plain edge leads to
  `approval`. A conditional edge would draw three branches that all end at
  the same node.

## Alternatives considered

- **LangChain chat models.** Provider-agnostic, but a large dependency for
  one call, and its structured-output wrapper hides the stop reason we need
  to detect refusals.
- **Real routing nodes** (`prepare_rejection`, `flag_manual_review`, ...).
  Adds three trivial nodes so the diagram has branches; the decision still
  belongs to the human.

## Consequences

- Comparing models (Phase 7) means changing `VENDORGATE_LLM_MODEL`. Another
  provider would need a second `RequestParser` implementation.
- Parser tests drive the real SDK over a mocked HTTP transport, so request
  shape (fenced input, `output_config`, no `temperature`) is checked without
  paid calls. Phase 2 makes no live LLM call.
- Approver tooling reads the recommendation and reasons from `RiskScore`;
  nothing depends on graph topology to know the route.
