import json
from typing import Any

from evals.report import render
from evals.run import dump_result


def review_run(name: str, tier: str) -> dict[str, Any]:
    return {
        "name": name,
        "config": {"suite": "golden", "model": "m", "prompts": {"policy": "v2", "contract": "v1"}},
        "summary": {
            "reviews": 1,
            "metrics": {"tier_acceptable": {"mean": 0.5, "n": 2}},
            "tier_stability": 1.0,
            "cost_per_review_usd": 0.0027,
            "latency_p50_s": 30.0,
            "latency_p95_s": 50.0,
            "high_tier_recommended_approve": 1,
        },
        "rows": [
            {
                "case_id": "tallyboard",
                "repeat": 0,
                "outputs": {"tier": tier, "findings": [{"category": "liability_cap"}]},
                "expectations": {"tiers": ["low", "medium"], "must_find": ["auto_renewal"]},
                "scores": {"tier_acceptable": 0.0, "required_findings_recall": 0.0},
                "judge_grades": [],
            }
        ],
    }


def test_results_page_lists_runs_and_misses() -> None:
    page = render(
        [
            review_run("golden-v1", "high"),
            {
                "name": "retrieval",
                "suite": "retrieval",
                "summary": {"queries": 20, "recall_at_5": 0.95, "hit_at_1": 1.0, "mrr": 1.0},
            },
        ]
    )

    assert "| golden-v1 | m | policy=v2 | 1 | 0.50 |" in page
    assert "| tallyboard | 0 | low, medium | high | auto_renewal |" in page
    assert "| retrieval | 20 | 0.95 | 1.00 | 1.00 |" in page


def test_result_files_round_trip_with_one_line_per_row() -> None:
    payload = {"name": "n", "summary": {"reviews": 2}, "rows": [{"a": 1}, {"b": [1, 2]}]}

    text = dump_result(payload)

    assert json.loads(text) == payload
    assert '    {"a":1},\n    {"b":[1,2]}' in text
