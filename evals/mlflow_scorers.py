"""The deterministic scorers and the precomputed judge score, as MLflow scorers.

MLflow's harness calls each scorer per row. A scorer that does not apply to
a row (None) is reported as such rather than as a zero.
"""

from typing import Any

from mlflow.entities import Feedback
from mlflow.genai.scorers import Scorer, scorer

from evals.scorers import SCORERS, ScoreFn

_NOT_APPLICABLE = "not tested by this case"


def mlflow_scorers() -> list[Scorer]:
    """One MLflow scorer per deterministic scorer, plus `rationale_quality`."""
    scorers = [_wrap(name, fn) for name, fn in SCORERS.items()]

    @scorer(name="rationale_quality")
    def rationale_quality(outputs: dict[str, Any]) -> Feedback:
        value = outputs.get("rationale_quality")
        if value is None:
            return Feedback(value=None, rationale="not judged")
        return Feedback(value=value, rationale="mean judge score, 1-5")

    return [*scorers, rationale_quality]


def _wrap(name: str, fn: ScoreFn) -> Scorer:
    @scorer(name=name)
    def run(outputs: dict[str, Any], expectations: dict[str, Any]) -> Feedback:
        if outputs.get("error"):
            return Feedback(value=0.0, rationale=f"review failed: {outputs['error']}")
        value = fn(outputs, expectations)
        return Feedback(value=value, rationale=_NOT_APPLICABLE if value is None else name)

    return run
