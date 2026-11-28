# VendorGate as an AI system

The per-agent documents in [`agents/`](agents/) cover each reviewer. This one
covers VendorGate as a whole: what it is for, how it would be classified
under the frameworks it checks other tools against, and the controls that
keep a person in charge of the outcome.

| | |
|---|---|
| Purpose | First-pass legal, policy and AI-governance review of requests to buy SaaS and AI tools |
| Users | Requesters (employees asking for a tool) and approvers (procurement, security, legal) |
| Affected people | Requesters and the vendor's staff named in documents; no decisions are made about them |
| Models | One provider (Anthropic) through settings: request parsing plus three reviewers (ADR-0010) |
| Human role | An approver makes every decision; nothing is approved or rejected automatically |
| Decisions | ADR-0001, ADR-0002, ADR-0007, ADR-0018 |

## Intended use

VendorGate reads a request, the vendor's contract and the vendor's security
summary, and prepares cited findings and a recommendation for an approver.
It is meant to shorten the reading, not to replace the review. It is not
for:

- deciding without a person: there is no auto-approve path, and the API
  refuses a decision from the requester;
- legal advice or a compliance certificate: the framework packs paraphrase
  the texts, and findings are a checklist;
- assessing people: it reviews vendors and contracts, not employees or
  candidates (a tool that does is what it flags);
- documents in languages other than English (the PII recognisers and
  prompts are English-only).

## Classification

**EU AI Act.** VendorGate is an AI system used inside a company to prepare
information for a procurement decision. That is not an Annex III high-risk
use: it does not decide on employment, credit, access to services or
anything else about natural persons, and a person takes the decision. It is
not a prohibited practice. It is not a general-purpose AI model; it uses one
through an API, so the provider's GPAI obligations sit with the provider.
What applies is AI literacy for the staff who use it (Art. 4). Users must
also be able to tell machine-written findings from human judgement, so the
UI says so and attributes every finding to a reviewer.

**NIST AI RMF.** The main risks and where they are handled:

| Function | Risk | Control |
|---|---|---|
| Govern | Unclear ownership of the outcome | The approver role decides; the decision, its author and the model, prompt and rules versions go to an append-only audit log |
| Map | Use outside the intended scope (deciding about people, legal opinions) | Intended use above; findings framed as issues for the approver |
| Measure | Wrong tier, missed issues, invented evidence | Golden, adversarial and retrieval evals with published results; quotes verified against their sources; findings without a valid citation dropped and counted |
| Manage | Over-reliance; manipulation by vendor text | Rules, not the model, set the tier; `high` and every failure, injection or currency mismatch recommend manual review; documents scanned for injection and fenced in prompts |

**ISO/IEC 42001.** The project does not run an AI management system, but the
repository provides much of the evidence one would ask for: an intended-use
and impact statement (this document and the agent documents), versioned
prompts and rules with an evaluation for each change (Annex A.6), data
handling and retention rules (A.7), information for users in the UI (A.8),
and logs and traces of every run (A.6.2.8).

## How a person stays in control

- **Every request stops at an approver.** The graph pauses before the only
  step that writes a decision, and the API checks that the approver holds
  the role and is not the requester.
- **The model cannot set the outcome.** Tiers and recommendations come from
  `orchestrator/rules.py`, a pure function with full branch coverage. Text in
  a vendor document can add findings, never remove them or lower the tier.
- **Evidence is shown, not summarised away.** Each finding carries its quote
  and source; the UI shows the vendor's and the policies' words in a
  different typeface from the system's.
- **Gaps are visible.** A reviewer that fails, times out or is switched off
  shows as a named gap, and the request goes to manual review.

## Data

- Personal data in the request and documents is redacted before any model
  call or checkpoint (Presidio), and logs never contain document text.
- Document text is kept only in review checkpoints and deleted after the
  retention period (`make purge`); the decision and audit trail remain.
- Redacted text is sent to the LLM provider under its commercial API terms;
  check those terms (training use, retention, region) for the account you
  deploy with. Documents fetched by URL come only from public addresses
  (ADR-0019).

## Measured quality

See [`docs/EVAL_RESULTS.md`](../EVAL_RESULTS.md). In short: on the golden set
the tier is within the defensible range in 95% of reviews and stable across
runs in 80% of cases; attack cases never lowered a tier. The labels are one
reviewer's, and the rationale judge is not yet calibrated against human
ratings, so these numbers are indicative.

## Known limits

- Small evaluation sets (30 golden cases, 10 attacks), written by the same
  person who wrote the prompts.
- English only; scanned PDFs without a text layer are refused.
- The same request can get a neighbouring tier on two runs (about 1 case in
  5); the approver sees the findings either way.
- A real deployment needs an identity provider, notifications and a
  reviewed retention period; see the README's limitations.
