# Policy & Security agent

| | |
|---|---|
| Service | `vendorgate.agents.policy` on port 8102, A2A JSON-RPC |
| Skill | `policy_review`: `ReviewTask` in, `{findings: [...]}` citing policy passages out |
| Tools | AnchorAG over MCP: `search` only (allowlist), on the `vendorgate-policies` collection |
| Model | `VENDORGATE_LLM_MODEL` (default `claude-haiku-5-5`), effort `low` |
| Prompt | `prompts/policy_review/v2.md` (v1 kept for comparison) |
| Decisions | ADR-0008, ADR-0013, ADR-0014, ADR-0015 |

## Intended use

First-pass check of a tool request and the vendor's security summary
against Halden Group's own procurement, information security and data
protection policies: spend approvals, certification, encryption, access
control, breach notification, data location and personal data. It points an
approver at the rules the request falls short of. It does not interpret
policy beyond what the cited passage says, and it does not grant exceptions.

## How it works

1. One structured LLM call plans up to six searches from the request.
2. Code runs them in parallel against AnchorAG and keeps passages above a
   relevance floor. If none are left, the review fails and goes to a human.
3. One call compares the request with the passages and returns issues, each
   naming the passage and copying the rule, plus topics no passage covered.
4. If topics were uncovered and the budget allows, code runs one more round
   of searches and the model reassesses once.
5. Code keeps an issue only if its quote is in the passage it names. The
   citation names the policy and section.

## Its own classification

It prepares information for a procurement decision taken by a human and
does not decide about people, so under the EU AI Act it is not a high-risk
use. NIST AI RMF risks: missed rules when retrieval misses a passage
(Measure), and over-reliance on a clean result (Manage).

## Guardrails

- The request, security summary and retrieved passages are fenced as
  untrusted data; instructions inside them are ignored.
- Quotes are checked against the cited passage in code; invented rules or
  passages never reach the approver.
- Only `search` can be called, on one collection; AnchorAG enforces its own
  allowlist as well. Search arguments are checked against AnchorAG's limits
  before the call.
- At most three LLM calls and two rounds of searches, within the
  per-review budget and deadline.
- AnchorAG logs the user it acts for, not the query text.

## Known limits

- It knows only what is in `data/policies/` as last ingested
  (`make ingest-policies`).
- Contract-term and AI-use rules in the policies are left to the Contract
  Risk and AI Governance agents; this agent reports only the policy and
  security categories.
- Retrieval is measured on its own (recall@5 1.00, hit@1 1.00 with the
  small CPU models, ADR-0021) and the agent end to end in
  `docs/EVAL_RESULTS.md`. The small models are English-only. Searches are
  capped in flight (ADR-0015); under heavy load a review can still time out
  and go to manual review.
