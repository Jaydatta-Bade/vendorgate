"""Spending limits for eval runs: per invocation, and in total across invocations.

Spend is the list-price cost of the tokens each review and judge call
reported. The running total lives in `evals/results/spend.json`, so the
total cap holds across separate `make evals` runs.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

LEDGER = Path(__file__).parent / "results" / "spend.json"


class BudgetExhaustedError(Exception):
    """Another call could take spending past a cap."""


@dataclass(slots=True)
class Budget:
    """Tracks spend for this run against a run cap and a total cap."""

    run_cap_usd: float
    total_cap_usd: float
    ledger: Path = LEDGER
    spent_usd: float = field(default=0.0, init=False)

    @property
    def previous_usd(self) -> float:
        """Spend recorded by earlier runs."""
        if not self.ledger.exists():
            return 0.0
        total: float = json.loads(self.ledger.read_text())["total_usd"]
        return total

    def check(self, next_cost_usd: float) -> None:
        """Refuse a call whose estimated cost would pass either cap."""
        if self.spent_usd + next_cost_usd > self.run_cap_usd:
            raise BudgetExhaustedError(
                f"run cap ${self.run_cap_usd:.2f} reached (spent ${self.spent_usd:.4f})"
            )
        if self.previous_usd + self.spent_usd + next_cost_usd > self.total_cap_usd:
            raise BudgetExhaustedError(
                f"total cap ${self.total_cap_usd:.2f} reached "
                f"(${self.previous_usd + self.spent_usd:.4f} spent in all runs)"
            )

    def add(self, cost_usd: float) -> None:
        """Record actual spend."""
        self.spent_usd += cost_usd

    def commit(self) -> None:
        """Add this run's spend to the ledger."""
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        total = self.previous_usd + self.spent_usd
        self.ledger.write_text(json.dumps({"total_usd": round(total, 6)}, indent=2) + "\n")
