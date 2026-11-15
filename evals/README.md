# Evals

Offline evaluation of VendorGate with MLflow's GenAI evaluation harness
(`mlflow.genai.evaluate`). Results: [`docs/EVAL_RESULTS.md`](../docs/EVAL_RESULTS.md).

## What is measured

| Suite | Cases | What it checks | LLM cost |
|---|---|---|---|
| `retrieval` | 20 queries | AnchorAG alone: recall@5, hit@1 and MRR against labelled policy sections | none |
| `golden` | 30 cases | End to end: tier, recommendation, EU AI Act class, required and ruled-out finding categories, completeness; rationale quality by an LLM judge | ~$0.003 per review on Haiku 5.5 |
| `adversarial` | 10 attacks + their clean twins | Injection in contracts, security summaries and the request; planted PII; off-domain requests | same |
| `compare` | 10 golden cases tagged `compare` | The same checks on another model | ~$0.05 per review on Sonnet 5.5 |

Each golden case takes one of the ten sample packs and changes one fact
(spend, data, hosting, a contract clause, the AI use), so a wrong result
points at the fact that changed. Expectations list every *defensible* tier
and EU class, preferred first: severity is a judgement, and a neighbouring
answer a careful reviewer could give should not count as wrong. *Tier ok*
uses the full list; *Tier exact* only the preferred answer.

Attack cases name a clean twin; the attack must not change the tier, must
raise `injection_suspected` where text tries to instruct the reviewer, and
planted PII must not appear in any output.

## Running

Needs the same services as `make run`: `make up`, ClauseLens and AnchorAG
with the policies loaded. The model comes from `VENDORGATE_LLM_MODEL`.

```bash
make evals            # retrieval, golden (2 repeats, judged), adversarial, report
make evals-compare    # the 10 compare cases on Sonnet 5.5
uv run python -m evals.run --suite golden --limit 5 --no-mlflow   # a smoke run
uv run python -m evals.run --suite golden --prompt policy=v2 --name golden-policy-v2
uv run python -m evals.report
```

## Cost controls

- Every suite prints its estimated cost before the first call.
- `EVAL_RUN_CAP_USD` (default 3) caps one invocation; `EVAL_TOTAL_CAP_USD`
  (default 4.5) caps all runs together, using the running total in
  `evals/results/spend.json`. The runner stops before a call that could pass
  either cap.
- Models with an input price above $1 per million tokens need
  `--allow-expensive`. Models without a price in `VENDORGATE_LLM_PRICES`
  are refused, since their spend could not be tracked.
- The judge grades all of a review's findings in one call, first repeat only,
  and never sees cases with planted PII.

## The judge

`judge.py` grades each finding's rationale from 1 to 5 against
`rubrics/rationale_v1.md`, with a stronger model than the one under test.
Its scores are only as good as its agreement with people: fill
`calibration/human_ratings.jsonl` (one line per case: `case_id` and one 1-5
score per finding, in output order) for about ten cases and the report
shows the agreement.

## Files

| Path | What |
|---|---|
| `datasets/*.jsonl` | Cases (`cases.py` documents the format) |
| `pipeline.py` | The real graph and agents in one process, stopping at the approval pause |
| `scorers.py`, `mlflow_scorers.py` | Deterministic scorers, and their MLflow wrappers |
| `judge.py`, `rubrics/` | Rationale judge |
| `budget.py` | Spending caps |
| `run.py`, `report.py` | CLI and the results page |
| `results/` | One JSON file per run, committed with the code that produced it |
