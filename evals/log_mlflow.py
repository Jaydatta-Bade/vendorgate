"""Log saved eval results to MLflow: `uv run python -m evals.log_mlflow <name> [...]`.

Runs MLflow's GenAI evaluation harness over the stored outputs, so results
can be logged (or re-logged) without calling the model again.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

from vendorgate.common.config import Settings, get_settings

RESULTS = Path(__file__).parent / "results"
EXPERIMENT = "vendorgate-evals"


def log_result(settings: Settings, name: str) -> None:
    """Log `evals/results/<name>.json` as one MLflow run; failures are reported, not raised."""
    import mlflow
    from mlflow.exceptions import MlflowException

    from evals.mlflow_scorers import mlflow_scorers

    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    payload = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
    if "rows" not in payload or "config" not in payload:
        print(f"{name}: not a review suite result; skipped", file=sys.stderr)
        return
    try:
        mlflow.set_tracking_uri(str(settings.mlflow_tracking_uri))
        mlflow.set_experiment(EXPERIMENT)
        with mlflow.start_run(run_name=name):
            mlflow.log_params(_params(payload["config"]))
            mlflow.genai.evaluate(data=_records(payload["rows"]), scorers=mlflow_scorers())
            mlflow.log_metrics(_summary_metrics(payload["summary"]))
    except MlflowException as exc:
        print(f"{name}: MLflow logging failed: {exc}", file=sys.stderr)
        return
    print(f"{name}: logged to MLflow experiment {EXPERIMENT!r}")


def _params(config: dict[str, Any]) -> dict[str, str]:
    return {k: json.dumps(v) if isinstance(v, dict) else str(v) for k, v in config.items()}


def _records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "inputs": {"case_id": r["case_id"], "repeat": r["repeat"]},
            "outputs": r["outputs"] | {"rationale_quality": r["scores"]["rationale_quality"]},
            "expectations": r["expectations"],
        }
        for r in rows
    ]


def _summary_metrics(summary: dict[str, Any]) -> dict[str, float]:
    metrics = {f"{k}_mean": v["mean"] for k, v in summary["metrics"].items()}
    metrics |= {k: v for k, v in summary.items() if isinstance(v, int | float)}
    return metrics


if __name__ == "__main__":
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    for result_name in sys.argv[1:]:
        log_result(get_settings(), result_name)
