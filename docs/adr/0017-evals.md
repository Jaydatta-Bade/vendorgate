# ADR-0017: Evals: MLflow GenAI harness, labelled one-fact variants, and hard spending caps

- Status: Accepted
- Date: 2026-11-15

## Context

Phase 7 has to back VendorGate's claims with numbers: how often the tier is
right, whether the agents find what they should, whether attacks change the
outcome, and what a review costs. The model is a judgement-maker, so some
answers are defensible in more than one way, and the same case can come out
differently on two runs. The API budget for all evals is about USD 4-5.

## Decision

- **MLflow's GenAI evaluation harness** (`mlflow.genai.evaluate`) with
  custom scorers. MLflow is already in the stack, so eval runs sit next to
  the per-review cost runs (ADR-0016). Scorers are plain functions over
  stored outputs; the same functions produce the committed JSON results,
  and results can be logged to MLflow later without calling the model.
- **Our runner, not the harness's `predict_fn`.** The runner drives the
  real graph and agents in one process with bounded concurrency, so it can
  enforce the budget, repeat cases, and pair each attack with its clean
  twin; the harness only scores.
- **Cases change one fact of a sample pack.** A wrong result points at the
  fact that changed. Edits are literal and must match exactly once, so a
  pack edit cannot silently turn a case into a different scenario.
- **Acceptable answers, not a single label.** Each case lists every
  defensible tier and EU class, preferred first. Results report both
  *acceptable* and *exact* accuracy, and *tier stability* across repeats.
- **Component evals beside end-to-end.** Policy retrieval is scored on its
  own (recall@5, MRR against labelled sections, no LLM), so a policy miss
  can be put down to retrieval or to the model.
- **LLM-as-judge only for rationale quality**, with a stronger model than
  the one under test, one call per review, and a human calibration set.
  Everything else is deterministic.
- **Hard spending caps.** Each run prints its estimate and stops before a
  call that could pass `EVAL_RUN_CAP_USD` or, across runs,
  `EVAL_TOTAL_CAP_USD` (ledger in `evals/results/spend.json`). Expensive
  models need an explicit flag; unpriced models are refused.

## Alternatives considered

- **DeepEval or Ragas.** Good metric libraries, but a second results store,
  and Ragas covers only retrieval; the retrieval metrics needed here are a
  few lines against labelled sections.
- **promptfoo.** Strong for prompt comparisons and red-teaming, but a Node
  toolchain and YAML configs beside a Python project.
- **The harness's `predict_fn`.** It runs predictions in worker threads
  with no hook for a spending cap or for pairing attacks with twins.
- **Single exact labels.** Simpler, but counts a defensible neighbouring
  tier as wrong and hides the difference between judgement and error.

## Consequences

- Small sample sizes (30 golden cases, 10 for model comparison) make the
  numbers indicative, not statistically strong; the results page says so.
- Labels encode one reviewer's reading of the policies and must be reviewed
  by a person; the judge needs human ratings before its scores are trusted.
- Eval runs need the same local services as `make run` and an API key, so
  they do not run in CI; the scorers, case loader and budget are unit-tested.
