"""The MLflow run logger against a real MLflow client and a local file store."""

from pathlib import Path
from uuid import uuid4

import pytest
from mlflow.tracking import MlflowClient
from structlog.testing import capture_logs

from vendorgate.common.cost import ModelPrice
from vendorgate.domain import DecisionOutcome, LLMUsage
from vendorgate.orchestrator.mlflow_log import DECISION_TAG, REQUEST_ID_TAG, MlflowReviewLog
from vendorgate.orchestrator.state import StepFailure

# MLflow's file store, used here instead of a server, still calls codecs.open().
pytestmark = pytest.mark.filterwarnings(
    r"ignore:codecs.open\(\) is deprecated:DeprecationWarning:mlflow"
)

PRICES = {"model-a": ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=5.0)}
USAGE = [
    LLMUsage(
        step="parse_request",
        model="model-a",
        llm_calls=1,
        input_tokens=1_000,
        output_tokens=200,
        duration_s=1.0,
    ),
    LLMUsage(
        step="contract_review",
        model="model-a",
        llm_calls=1,
        input_tokens=4_000,
        output_tokens=600,
        duration_s=4.0,
    ),
]


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MlflowClient:
    # A local file store needs no server; MLflow 3 asks for an explicit opt-in.
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    return MlflowClient(tracking_uri=(tmp_path / "mlruns").as_uri())


async def log_review(run_log: MlflowReviewLog, request_id: object) -> None:
    await run_log.review_paused(
        request_id,  # type: ignore[arg-type]
        seconds=12.5,
        score=None,
        usage=USAGE,
        failures=[StepFailure(step="policy_review", reason="agent down")],
        dropped_findings=1,
        tags={"vendorgate.llm_model": "model-a"},
    )


async def test_one_run_per_review_with_cost_and_tokens_per_step(client: MlflowClient) -> None:
    run_log = MlflowReviewLog(client, experiment="reviews", prices=PRICES)
    request_id = uuid4()

    await log_review(run_log, request_id)
    await log_review(run_log, request_id)  # a resumed run logs nothing new
    await run_log.decision_recorded(request_id, DecisionOutcome.APPROVED)

    experiment = client.get_experiment_by_name("reviews")
    assert experiment is not None
    (run,) = client.search_runs([experiment.experiment_id])
    metrics = run.data.metrics
    assert metrics["cost_usd"] == pytest.approx(0.009)
    assert metrics["contract_review.output_tokens"] == 600
    assert metrics["contract_review.duration_s"] == 4.0
    assert metrics["input_tokens"] == 5_000
    assert metrics["failed_steps"] == 1
    assert run.data.tags[REQUEST_ID_TAG] == str(request_id)
    assert run.data.tags[DECISION_TAG] == "approved"
    assert run.data.tags["vendorgate.llm_model"] == "model-a"


async def test_unpriced_models_leave_cost_out(client: MlflowClient) -> None:
    run_log = MlflowReviewLog(client, experiment="reviews", prices={})

    await log_review(run_log, uuid4())

    (run,) = client.search_runs([client.get_experiment_by_name("reviews").experiment_id])  # type: ignore[union-attr]
    assert "cost_usd" not in run.data.metrics
    assert "contract_review.cost_usd" not in run.data.metrics
    assert run.data.metrics["output_tokens"] == 800


async def test_an_unreachable_server_is_a_warning_not_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "1")
    run_log = MlflowReviewLog(
        MlflowClient(tracking_uri="http://127.0.0.1:9"), experiment="reviews", prices=PRICES
    )

    with capture_logs() as logs:
        await log_review(run_log, uuid4())
        await run_log.decision_recorded(uuid4(), DecisionOutcome.REJECTED)

    failures = [entry for entry in logs if entry["event"] == "mlflow_log_failed"]
    assert [entry["what"] for entry in failures] == ["review", "decision"]
