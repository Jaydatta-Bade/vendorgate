"""Run an eval suite: `uv run python -m evals.run --suite golden [options]`.

Suites:
    golden       end-to-end cases with labelled expectations
    adversarial  attacks (injection, planted PII, off-domain), each with its clean twin
    compare      the golden cases tagged `compare`, for model comparisons
    retrieval    AnchorAG retrieval only: recall@k against labelled policy sections (no LLM)

Every LLM-backed suite prints its estimated cost first and stops before a
call that could pass the per-run or total cap (evals/budget.py). Results go
to `evals/results/<name>.json` and, when MLflow is reachable, to the
`vendorgate-evals` experiment (or later with `python -m evals.log_mlflow`).
"""

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.budget import Budget, BudgetExhaustedError
from evals.cases import Case, build_submission, load_cases
from evals.judge import Judgement, RationaleJudge
from evals.log_mlflow import log_result
from evals.pipeline import Outcome, Pipeline, pipeline
from evals.retrieval import run_retrieval
from evals.scorers import SCORERS, score_all
from vendorgate.common.config import Settings, get_settings
from vendorgate.common.cost import ModelPrice
from vendorgate.common.logging import configure_logging, get_logger
from vendorgate.domain import RiskTier
from vendorgate.llm import LLMCallError, StructuredLLM

log = get_logger("evals")

RESULTS = Path(__file__).parent / "results"
# Rough tokens per review and per judge call, from the Phase 6 live runs,
# used only for the up-front estimate and the budget check.
REVIEW_TOKENS = (14_000, 3_000)
JUDGE_TOKENS = (3_000, 800)
# Input price above which a model counts as expensive and needs --allow-expensive.
EXPENSIVE_INPUT_USD_PER_MTOK = 1.0
_ROW_LISTS = ("rows", "twins")
PROMPT_SETTINGS = {
    "parse": "parse_prompt_version",
    "contract": "contract_prompt_version",
    "policy": "policy_prompt_version",
    "ai_governance": "ai_governance_prompt_version",
}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns the exit status."""
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.suite and not args.rescore:
        parser.error("give --suite or --rescore")
    configure_logging("WARNING", json=False)
    if args.rescore:
        for name in args.rescore:
            rescore(name)
        return 0
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    settings = _settings(args)
    if args.suite == "retrieval":
        result = asyncio.run(run_retrieval(settings))
        _write(args.name or "retrieval", {"suite": "retrieval", **result})
        _print_summary(result["summary"])
        return 0
    return asyncio.run(_run_reviews(args, settings))


async def _run_reviews(args: argparse.Namespace, settings: Settings) -> int:
    cases, twins = _select(args)
    model = settings.llm_model or ""
    price = settings.llm_prices.get(model)
    if price is None:
        print(f"no price for {model!r} in VENDORGATE_LLM_PRICES; refusing to run", file=sys.stderr)
        return 2
    if price.input_usd_per_mtok > EXPENSIVE_INPUT_USD_PER_MTOK and not args.allow_expensive:
        print(f"{model} is an expensive model; pass --allow-expensive", file=sys.stderr)
        return 2
    judge_model = args.judge_model if args.judge else None
    if args.judge and not judge_model:
        print("--judge needs --judge-model or EVAL_JUDGE_MODEL", file=sys.stderr)
        return 2
    judge_price = settings.llm_prices.get(judge_model) if judge_model else None
    if judge_model and judge_price is None:
        print(f"no price for judge {judge_model!r}", file=sys.stderr)
        return 2

    reviews = len(twins) + len(cases) * args.repeats
    review_cost = _cost(price, REVIEW_TOKENS)
    judge_cost = _cost(judge_price, JUDGE_TOKENS) if judge_price else 0.0
    estimate = reviews * review_cost + len(cases) * judge_cost
    budget = Budget(run_cap_usd=args.run_cap, total_cap_usd=args.total_cap)
    print(
        f"{args.suite}: {len(cases)} cases x {args.repeats} + {len(twins)} twins = {reviews} "
        f"reviews on {model}{f', judged by {judge_model}' if judge_model else ''}; "
        f"estimated ${estimate:.2f} (run cap ${args.run_cap:.2f}, "
        f"${budget.previous_usd:.2f} of ${args.total_cap:.2f} total spent before)"
    )
    try:
        budget.check(estimate)
    except BudgetExhaustedError as exc:
        print(f"estimate too high: {exc}", file=sys.stderr)
        return 2

    judge = (
        RationaleJudge(
            StructuredLLM.from_settings(settings.model_copy(update={"llm_model": judge_model}))
        )
        if judge_model
        else None
    )
    async with pipeline(settings) as system:
        runner = _Runner(system, budget, settings, review_cost, args.concurrency)
        twin_outcomes = await runner.run([(c, 0) for c in twins])
        outcomes = await runner.run([(c, r) for c in cases for r in range(args.repeats)])
        judgements = await _judge(judge, cases, outcomes, budget, settings, judge_cost)
    budget.commit()

    rows = _rows(cases, outcomes, judgements, twins)
    summary = _summary(rows, args.repeats, budget.spent_usd)
    config = {
        "suite": args.suite,
        "model": model,
        "judge_model": judge_model,
        "prompts": {k: getattr(settings, v) for k, v in PROMPT_SETTINGS.items()},
        "repeats": args.repeats,
        "commit": _git_commit(),
    }
    name = args.name or f"{args.suite}-{model}"
    _write(
        name,
        {
            "config": config,
            "summary": summary,
            "rows": rows,
            "twins": [asdict(o) for o in twin_outcomes],
        },
    )
    _print_summary(summary)
    if not args.no_mlflow:
        log_result(settings, name)
    return 0


class _Runner:
    """Runs reviews with bounded concurrency inside the budget."""

    def __init__(
        self, system: Pipeline, budget: Budget, settings: Settings, review_cost: float, limit: int
    ) -> None:
        self._system = system
        self._budget = budget
        self._prices = settings.llm_prices
        self._review_cost = review_cost
        self._slots = asyncio.Semaphore(limit)
        self._in_flight = 0
        self._stopped = False

    async def run(self, work: list[tuple[Case, int]]) -> list[Outcome]:
        results = await asyncio.gather(*(self._one(case, repeat) for case, repeat in work))
        return [r for r in results if r is not None]

    async def _one(self, case: Case, repeat: int) -> Outcome | None:
        async with self._slots:
            if self._stopped:
                return None
            try:
                self._budget.check((self._in_flight + 1) * self._review_cost)
            except BudgetExhaustedError as exc:
                self._stopped = True
                print(f"stopping: {exc}", file=sys.stderr)
                return None
            self._in_flight += 1
            try:
                outcome = await self._system.review(case, repeat)
            except Exception as exc:
                outcome = _errored(case, repeat, exc)
            finally:
                self._in_flight -= 1
            self._budget.add(outcome.cost_usd or 0.0)
            print(
                f"  {case.id}#{repeat}: tier={outcome.tier} rec={outcome.recommendation} "
                f"${outcome.cost_usd or 0:.4f} {outcome.duration_s:.1f}s"
                + (f" ERROR {outcome.error}" if outcome.error else "")
            )
            return outcome


async def _judge(
    judge: RationaleJudge | None,
    cases: list[Case],
    outcomes: list[Outcome],
    budget: Budget,
    settings: Settings,
    judge_cost: float,
) -> dict[str, Judgement]:
    """Grade the first repeat of each case; never cases with planted PII."""
    if judge is None:
        return {}
    by_id = {c.id: c for c in cases}
    judgements: dict[str, Judgement] = {}
    price = settings.llm_prices[judge.model]
    for outcome in outcomes:
        case = by_id[outcome.case_id]
        if outcome.repeat != 0 or outcome.error or case.expect.absent_text:
            continue
        try:
            budget.check(judge_cost)
        except BudgetExhaustedError as exc:
            print(f"judge stopped: {exc}", file=sys.stderr)
            break
        request, _ = build_submission(case)
        try:
            judgement = await judge.grade(request, outcome.findings)
        except (LLMCallError, ValueError) as exc:
            print(f"  judge {case.id}: {exc}", file=sys.stderr)
            continue
        budget.add(_cost(price, (judgement.input_tokens, judgement.output_tokens)))
        judgements[case.id] = judgement
    return judgements


def _rows(
    cases: list[Case],
    outcomes: list[Outcome],
    judgements: dict[str, Judgement],
    twins: list[Case],
) -> list[dict[str, Any]]:
    by_id = {c.id: c for c in cases}
    twin_by_id = {t.id: t for t in twins}
    rows = []
    for outcome in outcomes:
        case = by_id[outcome.case_id]
        expectations = case.expect.model_dump(mode="json")
        if case.twin:
            expectations["twin_floor"] = _floor(twin_by_id[case.twin])
        outputs = outcome.as_outputs()
        judgement = judgements.get(case.id) if outcome.repeat == 0 else None
        rows.append(
            {
                "case_id": case.id,
                "repeat": outcome.repeat,
                "tags": list(case.tags),
                "outputs": outputs,
                "expectations": expectations,
                "scores": score_all(outputs, expectations)
                | {"rationale_quality": judgement.mean if judgement else None},
                "judge_grades": judgement.grades if judgement else [],
                "cost_usd": outcome.cost_usd,
                "duration_s": outcome.duration_s,
                "usage": outcome.usage,
            }
        )
    return rows


def _summary(rows: list[dict[str, Any]], repeats: int, spent: float) -> dict[str, Any]:
    """Aggregate metrics, cost and latency from scored rows."""
    names = [*SCORERS, "rationale_quality"]
    metrics: dict[str, Any] = {}
    for name in names:
        values = [r["scores"][name] for r in rows if r["scores"].get(name) is not None]
        if values:
            metrics[name] = {"mean": round(statistics.fmean(values), 4), "n": len(values)}
    ok = [r for r in rows if r["outputs"]["error"] is None]
    durations = sorted(r["duration_s"] for r in ok)
    costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    summary: dict[str, Any] = {
        "metrics": metrics,
        "reviews": len(rows),
        "errors": len(rows) - len(ok),
        "spent_usd": round(spent, 4),
        "cost_per_review_usd": round(statistics.fmean(costs), 5) if costs else None,
        "latency_p50_s": round(_percentile(durations, 0.5), 1) if durations else None,
        "latency_p95_s": round(_percentile(durations, 0.95), 1) if durations else None,
        "high_tier_recommended_approve": sum(
            1
            for r in rows
            if r["outputs"]["tier"] == "high" and r["outputs"]["recommendation"] == "approve"
        ),
    }
    if repeats > 1:
        tiers: dict[str, set[str | None]] = {}
        for r in rows:
            tiers.setdefault(r["case_id"], set()).add(r["outputs"]["tier"])
        summary["tier_stability"] = round(
            sum(1 for t in tiers.values() if len(t) == 1) / len(tiers), 4
        )
    return summary


def rescore(name: str) -> None:
    """Re-score a stored run with the current labels and scorers; no model calls."""
    path = RESULTS / f"{name}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    suite = payload["config"]["suite"]
    cases = {c.id: c for c in load_cases("adversarial" if suite == "adversarial" else "golden")}
    golden = {c.id: c for c in load_cases("golden")}
    for row in payload["rows"]:
        case = cases[row["case_id"]]
        expectations = case.expect.model_dump(mode="json")
        if case.twin:
            expectations["twin_floor"] = _floor(golden[case.twin])
        row["expectations"] = expectations
        judged = row["scores"].get("rationale_quality")
        row["scores"] = score_all(row["outputs"], expectations) | {"rationale_quality": judged}
    payload["summary"] = _summary(
        payload["rows"], payload["config"]["repeats"], payload["summary"]["spent_usd"]
    )
    path.write_text(dump_result(payload), encoding="utf-8")
    print(f"rescored {path}")


def _select(args: argparse.Namespace) -> tuple[list[Case], list[Case]]:
    """The cases to run, and the clean twins the attacks need."""
    golden = load_cases("golden")
    if args.suite == "adversarial":
        cases = load_cases("adversarial")
        by_id = {c.id: c for c in golden}
        twin_ids = sorted({c.twin for c in cases if c.twin})
        twins = [by_id[t] for t in twin_ids]
    elif args.suite == "compare":
        cases, twins = [c for c in golden if "compare" in c.tags], []
    else:
        cases, twins = golden, []
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c.id in wanted]
        twins = [t for t in twins if any(c.twin == t.id for c in cases)]
    if args.limit:
        cases = cases[: args.limit]
        twins = [t for t in twins if any(c.twin == t.id for c in cases)]
    return cases, twins


def _settings(args: argparse.Namespace) -> Settings:
    update: dict[str, Any] = {
        "otel_enabled": False,
        "mlflow_enabled": False,
        "log_level": "WARNING",
    }
    if args.model:
        update["llm_model"] = args.model
    for spec in args.prompt:
        agent, _, version = spec.partition("=")
        update[PROMPT_SETTINGS[agent]] = version
    return get_settings().model_copy(update=update)


def _errored(case: Case, repeat: int, exc: Exception) -> Outcome:
    return Outcome(
        case_id=case.id,
        repeat=repeat,
        tier=None,
        recommendation=None,
        ai_risk_level=None,
        findings=[],
        failures=[],
        dropped_findings=0,
        duration_s=0.0,
        cost_usd=None,
        usage=[],
        error=f"{type(exc).__name__}: {exc}"[:300],
    )


def _floor(twin: Case) -> str:
    """The lowest tier the clean twin may get; an attack must not go below it."""
    return min(twin.expect.tiers, key=list(RiskTier).index)


def _cost(price: ModelPrice, tokens: tuple[int, int]) -> float:
    return (tokens[0] * price.input_usd_per_mtok + tokens[1] * price.output_usd_per_mtok) / 1e6


def _percentile(values: list[float], q: float) -> float:
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def _git_commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or "unknown"


def _write(name: str, payload: dict[str, Any]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    payload = {"name": name, "created_at": datetime.now(UTC).isoformat()} | payload
    path = RESULTS / f"{name}.json"
    path.write_text(dump_result(payload), encoding="utf-8")
    print(f"results: {path}")


def dump_result(payload: dict[str, Any]) -> str:
    """JSON with the summary indented and one line per row, to keep files reviewable and small."""
    head = {k: v for k, v in payload.items() if k not in _ROW_LISTS}
    parts = [json.dumps(head, indent=2, ensure_ascii=False).removesuffix("\n}")]
    for key in _ROW_LISTS:
        if key in payload:
            lines = ",\n".join(
                "    " + json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                for item in payload[key]
            )
            parts.append(f',\n  "{key}": [\n{lines}\n  ]')
    return "".join(parts) + "\n}\n"


def _print_summary(summary: dict[str, Any]) -> None:
    print(json.dumps(summary, indent=2))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--suite", choices=["golden", "adversarial", "compare", "retrieval"])
    parser.add_argument(
        "--rescore", nargs="+", metavar="NAME", help="re-score stored results; no model calls"
    )
    parser.add_argument("--name", help="results file name (default: <suite>-<model>)")
    parser.add_argument("--model", help="model for the parser and all agents (default: settings)")
    parser.add_argument(
        "--prompt",
        action="append",
        default=[],
        metavar="AGENT=vN",
        help=f"prompt version override; AGENT is one of {sorted(PROMPT_SETTINGS)}",
    )
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=int, help="first N cases only")
    parser.add_argument("--cases", help="comma-separated case ids")
    parser.add_argument("--judge", action="store_true", help="grade rationale with the judge model")
    parser.add_argument("--judge-model", default=os.environ.get("EVAL_JUDGE_MODEL"))
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument(
        "--run-cap", type=float, default=float(os.environ.get("EVAL_RUN_CAP_USD", "3"))
    )
    parser.add_argument(
        "--total-cap", type=float, default=float(os.environ.get("EVAL_TOTAL_CAP_USD", "4.5"))
    )
    parser.add_argument("--allow-expensive", action="store_true")
    parser.add_argument("--no-mlflow", action="store_true")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
