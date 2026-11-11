# ADR-0008: MCP for tools, A2A for agents

- Status: Accepted
- Date: 2026-11-08

## Context

VendorGate talks to two kinds of remote components: specialist agents that
own a whole review, and tool servers (ClauseLens, AnchorAG) that provide
deterministic capabilities. Both could be wrapped in either protocol, and
mixing them without a rule makes the architecture hard to explain.

AnchorAG today exposes only an HTTP API over a single arXiv corpus. It has no
MCP server and no way to keep a separate policy corpus.

## Decision

- **A2A** between the orchestrator and the three specialist agents. Each
  agent has its own LLM loop, prompts, evals and owner, and is delegated a
  whole task.
- **MCP** between an agent and its tools. The Contract Risk agent calls
  ClauseLens (`segment_clauses`, `verify_spans`, taxonomy resources); the
  Policy & Security agent calls AnchorAG (`search`).
- AnchorAG is consumed as a tool, not an agent: the Policy agent needs raw
  chunks with stable IDs to reason over and cite.
- AnchorAG gains markdown ingestion, a `collection` dimension and an MCP
  server exposing `search(query, collection)`. Company policies from
  `data/policies/` are ingested once into `vendorgate-policies`. This work
  lives in the AnchorAG repo and is planned and approved separately.
- ClauseLens runs as a local container in Compose rather than via its public
  deployment, so contract text never leaves the machine and its per-IP rate
  limit does not apply.

## Alternatives considered

- **AnchorAG as an A2A agent.** Returns finished answers; the Policy agent
  would lose access to the evidence it must cite.
- **Plain HTTP to AnchorAG.** Works, but every agent would need a bespoke
  client, and tool discovery and schemas come free with MCP.
- **A policy index inside VendorGate.** Self-contained, but duplicates a
  retrieval stack that already exists and is evaluated.

## Consequences

- VendorGate never reads AnchorAG's database; the MCP contract is the boundary.
- AnchorAG's embedding models are large; the 10-minute local demo needs a
  prebuilt image or a lightweight embedding mode (tracked in Phase 5/8).
- Identity is forwarded on both A2A and MCP hops (ADR-0004).
