# ADR-0015: Policy evidence: retrieval only, a relevance floor, checked quotes

- Status: Accepted
- Date: 2026-11-15

## Context

The Policy & Security agent judges a request against Halden Group's
policies, which live in AnchorAG's `vendorgate-policies` collection
(ADR-0008). AnchorAG can answer questions itself, but an answer is prose
the agent cannot cite. Its reranker returns a score for every passage,
including unrelated ones; on the sample policies a relevant passage scores
around 0.3 and an unrelated one well below 0.05. AnchorAG's chunk ids
change whenever a document is re-ingested.

## Decision

- **Retrieval only.** The agent calls AnchorAG's `search` tool, which
  returns ranked passages and never calls an LLM. The agent writes its own
  findings from those passages.
- **A fixed workflow with one follow-up** (ADR-0014). One LLM call plans up
  to `policy_max_queries` searches. Code runs them in parallel and keeps
  passages scoring at least `policy_min_relevance` (default 0.05). One call
  assesses the vendor and lists topics no passage covered. If any are
  listed and a call is left in the budget, code runs one more round of
  searches for them and the model reassesses once. No further rounds.
- **No relevant policy text fails the review.** A review with nothing to
  judge against goes to manual review instead of passing with no findings.
- **Quotes are checked in code.** Each finding names the chunk id of the
  passage stating the rule and copies the rule. The quote must appear in
  that passage, ignoring differences in whitespace only (policies are
  hard-wrapped markdown); otherwise the finding is dropped.
- **Citations name the document and section, not the chunk.** `source_id`
  is `"<document title> § <section>"`, which survives re-ingestion. Chunk
  ids are used only inside one review.
- **Severity comes from the model**, guided by a rubric in the prompt, as
  for contracts: whether a gap is a hard requirement or needs an exception
  depends on the wording of the rule.

## Alternatives considered

- **AnchorAG's own `/query` answers.** No passage-level citations, an LLM
  key in AnchorAG, and a second model whose output we would have to trust.
- **An open tool loop** where the model searches as often as it likes.
  Harder to bound and test; the follow-up round covers the gap a single
  pass leaves.
- **Exact-match quotes.** A rule copied across a hard line break differs
  from the passage only in whitespace, so exact matching would drop valid
  findings; whitespace-insensitive matching still rejects any change of
  words.
- **Top-k without a floor.** Sends unrelated passages to the model, which
  then cites them.

## Consequences

- At most three LLM calls and `2 × policy_max_queries` searches per review.
- The relevance floor is a tuning knob measured with the Phase 7 evals; too
  high fails reviews, too low adds noise.
- Citations stay meaningful after re-ingestion, but a policy edit that
  changes a rule's wording makes old quotes historical; the audit trail
  keeps the quote as it was at review time.
- AnchorAG accepted connections from localhost only, so the Policy agent
  ran on the host and was disabled in the Compose `app` profile. Since
  Phase 8 AnchorAG runs as a container and the Policy agent runs in Compose
  as well (ADR-0021).

## Addendum (Phase 8): bounded search concurrency

The Phase 7 evals showed about 1 in 12 policy reviews failing on a search
timeout when several reviews ran at once. AnchorAG reranks on CPU and
handles about one search per second, and each review sends up to six
searches at once, so with 24 searches in flight each one waited 22-25 s on
the server, just under the 30 s MCP timeout.

The Policy agent now allows at most `policy_search_concurrency` (4) searches
in flight across all its reviews. The wait for a slot happens in the agent,
and `policy_search_timeout_s` (60 s) covers only the search itself. With the
same 24 searches, total time is unchanged (the server is the bottleneck),
but each search runs in about 4 s once it has a slot, far from the timeout.
