# ADR-0021: AnchorAG as a container with small CPU models

- Status: Accepted
- Date: 2026-11-29

## Context

The Policy agent searches company policies through AnchorAG over MCP
(ADR-0008, ADR-0015). Until now AnchorAG ran on the host from its own
checkout, with its own Postgres and two large models: bge-m3 for embeddings
and bge-reranker-v2-m3 for reranking, about 4.5GB together. That had three
costs:

- A first run downloaded 4.5GB of models before the first review.
- AnchorAG accepted localhost connections only, so the Policy agent was
  switched off in the all-container Compose profile.
- On CPU the large reranker took about 1.9 s per search. Under load,
  searches queued long enough to time out (ADR-0015 addendum).

The LLM work stays with the model provider either way. Only retrieval runs
locally, and it already did.

## Decision

- **AnchorAG reads its models from settings** (`EMBEDDING_MODEL`,
  `EMBEDDING_DIM`, `RERANKER_MODEL`). Its defaults stay the benchmarked
  large pair. The vector column's size is fixed when the schema is created,
  so AnchorAG checks it at startup and on ingestion, and refuses to run with
  a model of another size. This change was made in the AnchorAG repository
  with approval.
- **AnchorAG ships a Dockerfile**: CPU-only torch (no CUDA libraries), a
  non-root user, models downloaded at build time, no network access to the
  model hub at run time, and a health check.
- **VendorGate builds that image in Compose** (`anchorag` service, from
  `ANCHORAG_DIR`, default `../anchorag`) with a small English pair:
  - `BAAI/bge-small-en-v1.5` (384 dimensions, about 130MB) for embeddings;
  - `cross-encoder/ms-marco-MiniLM-L6-v2` (about 90MB) for reranking.

  Its index lives in an `anchorag` database on VendorGate's Postgres, which
  a one-shot `anchorag-db` service creates if missing. The port is published
  on 127.0.0.1 only, because the MCP server has no authentication of its
  own; inside the Compose network only the Policy agent calls it.
- `make run` starts it like ClauseLens. `make ingest-policies` runs the
  ingestion inside the same image, so documents and queries always use the
  same embedding model. The `app` profile now runs the Policy agent too.

## Measurements

On the 20-query retrieval eval (no LLM), on this machine:

| | Large pair (host) | Small pair (container, CPU) |
|---|---|---|
| Recall@5 / Hit@1 / MRR | 0.95 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 |
| Model download | about 4.5GB | about 220MB |
| Rerank time, one search | about 1.9 s | about 0.2 s |
| Rerank time, four searches at once | 4-5 s each (Phase 7 load) | about 0.8 s each |

- A cold image build took 2 min 45 s and the image is 637MB to pull.
- `make ingest-policies` took 6 s.
- `make demo` took 18 s with images built.
- A small review took about 10 s, both with `make run` and with the
  all-container `app` profile, with no failed steps.

## Alternatives considered

- **Keep the large models on the host.** Best on long or multilingual text,
  but heavy for a demo, slow on CPU, and kept the Policy agent out of the
  container setup. Still available: set the three model settings back.
- **Hosted embedding and reranking APIs** (Voyage, Cohere, OpenAI). Nothing
  to download, but a second vendor, API key and bill, a network call per
  search, and company policy text leaving the deployment.
- **No retrieval: all policies in the prompt.** Works for four short
  policies, but not for a real policy library. It would also drop the cited
  passages the rules and the approver rely on.
- **Prebuilt image with the index baked in.** Faster to start, but the
  index would go stale whenever `data/policies/` changes. Ingestion takes
  seconds, so it stays a step.

## Consequences

- The small models are English-only, like the PII recognisers and prompts
  (`docs/governance/system.md`). A multilingual policy library should go
  back to bge-m3, or to a hosted model behind the same settings.
- The eval set is small (20 queries over 4 policies). A larger policy
  library needs a re-run of `make evals` with its own retrieval labels
  before trusting the small pair.
- The relevance floor (`policy_min_relevance`, 0.05) was tuned on the large
  reranker. It behaved the same on the probe and the retrieval eval, but
  scores from the two models are not interchangeable: re-tune it when
  changing the reranker.
- A database built with one embedding model cannot be searched with
  another. Switching models means a new database (or dropping the
  `anchorag` database) and re-ingesting.
- AnchorAG uses VendorGate's Postgres superuser credentials in its own
  database. That is acceptable for local Compose. A real deployment would
  give it its own role.
