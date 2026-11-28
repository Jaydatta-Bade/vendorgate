# AI Governance agent

| | |
|---|---|
| Service | `vendorgate.agents.governance` on port 8103, A2A JSON-RPC |
| Skill | `ai_governance_review`: `ReviewTask` in, AI governance assessment out |
| Model | `VENDORGATE_LLM_MODEL` (default `claude-haiku-5-5`), effort `low` |
| Prompt | `prompts/ai_governance/v2.md` (v1 kept for comparison) plus the framework packs in `data/frameworks/` |
| Decisions | ADR-0006, ADR-0013, ADR-0014 |

## Intended use

First-pass reading of how an employee would use a vendor's tool, against
paraphrased criteria from the EU AI Act, the NIST AI RMF and ISO/IEC 42001.
It flags issues for a human approver. It does not give legal advice, does
not certify compliance, and does not decide approval: the risk tier comes
from deterministic rules and a human decides.

## How it works

1. The orchestrator sends the redacted request, its parsed summary and the
   vendor's security summary, with a delegated token for this agent only.
2. One structured LLM call names the EU risk class and, per framework, the
   criteria at issue with a short explanation.
3. Code turns that into findings. Severity, category and citation come from
   the pack. Unknown criterion ids are dropped. The risk class is raised to
   match any classification criterion the model flagged. A `not_ai` result
   carries no findings.

## Its own classification

VendorGate uses this agent to prepare information for a human decision on
procurement. It does not make decisions about people, so under the EU AI Act
it is not a high-risk use. Its findings are marked by review and framework
in the API, and the web UI states that findings are written by AI reviewers
and that the approver decides. Under the NIST AI RMF the main
risks are mis-classification (Map/Measure) and over-reliance (Manage),
mitigated below.

## Guardrails

- Request and vendor text are fenced as untrusted data; the prompt tells the
  model to ignore instructions inside them.
- Output must match a fixed schema; any framework missing fails the review.
- Per-review budget: one deadline, a cap on LLM calls and output tokens.
- Calls need a short-lived token naming the user and the orchestrator.
- Any failure routes the request to manual review; it never reads as a pass.

## Known limits

- The packs paraphrase the frameworks; they are not the legal texts.
- The model sees only what the requester and vendor wrote; missing evidence
  is reported as an issue, not investigated.
- Measured in `docs/EVAL_RESULTS.md` (EU AI Act class correct in 100% of
  golden reviews with prompt v2). The labels are one reviewer's reading, so
  treat results as a checklist for the approver, not a classification.
