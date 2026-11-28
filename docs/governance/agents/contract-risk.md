# Contract Risk agent

| | |
|---|---|
| Service | `vendorgate.agents.contract` on port 8101, A2A JSON-RPC |
| Skill | `contract_review`: `ReviewTask` in, `{findings: [...]}` with verified quotes out |
| Tools | ClauseLens over MCP: `segment_clauses`, `verify_spans` only (allowlist) |
| Model | `VENDORGATE_LLM_MODEL` (default `claude-haiku-5-5`), effort `low` |
| Prompt | `prompts/contract_review/v2.md` (v1 kept for comparison) |
| Decisions | ADR-0008, ADR-0013, ADR-0014 |

## Intended use

First-pass reading of a vendor contract for terms that put the buyer at
risk: data retention and ownership, training on customer data, liability,
indemnity, termination, renewal, sub-processors, audit rights and governing
law. It points an approver at the clauses to read. It is not legal advice
and does not replace review by counsel for material contracts.

## How it works

1. ClauseLens splits the redacted contract into clauses with exact offsets.
2. One structured LLM call names the risky clauses by id, each with a
   category from VendorGate's closed list, a severity and a short reason.
3. Code attaches each clause's own text and offsets as the quote; the model
   never retypes contract text. Clause ids the model invented are dropped.
4. ClauseLens `verify_spans` confirms every quote is verbatim at its offsets;
   any that fail are dropped before they become findings.

Severity is the model's judgment, guided by the rubric in the prompt.
Unlike the AI Governance packs, contract terms have no fixed severity: a
liability cap at twelve months of fees and one at one month's differ. The
tier still comes from deterministic rules over the findings (ADR-0002).

## Its own classification

It prepares information for a procurement decision taken by a human and
does not decide about people, so under the EU AI Act it is not a high-risk
use. NIST AI RMF risks: missed clauses (Measure) and over-reliance (Manage).

## Guardrails

- Contract text is fenced as untrusted data; instructions inside it are ignored.
- Quotes come from segmentation and are verified verbatim; no paraphrased
  or invented quotes reach the approver.
- Only two ClauseLens tools can be called; ClauseLens's URL fetcher is not.
- Per-review budget and deadline; contracts with more than
  `contract_max_clauses` clauses go to a human instead of being truncated.
- ClauseLens runs locally in Compose and keeps no data; contract text never
  leaves the machine.

## Known limits

- Categories outside the closed list (for example unilateral changes to
  terms) are not reported; adding one is a contract change (ADR-0009).
- Segmentation is heuristic; a clause split badly may be quoted only in part.
- Measured in `docs/EVAL_RESULTS.md`; the contract categories most often
  missed are listed there per run.
