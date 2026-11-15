from pathlib import Path

import pytest
from evals.budget import Budget, BudgetExhaustedError


def test_run_cap_stops_before_the_call_that_would_pass_it(tmp_path: Path) -> None:
    budget = Budget(run_cap_usd=1.0, total_cap_usd=10.0, ledger=tmp_path / "spend.json")
    budget.add(0.8)

    budget.check(0.2)
    with pytest.raises(BudgetExhaustedError, match="run cap"):
        budget.check(0.3)


def test_total_cap_counts_earlier_runs(tmp_path: Path) -> None:
    ledger = tmp_path / "spend.json"
    first = Budget(run_cap_usd=5.0, total_cap_usd=4.0, ledger=ledger)
    first.add(3.5)
    first.commit()

    second = Budget(run_cap_usd=5.0, total_cap_usd=4.0, ledger=ledger)

    assert second.previous_usd == pytest.approx(3.5)
    with pytest.raises(BudgetExhaustedError, match="total cap"):
        second.check(1.0)
