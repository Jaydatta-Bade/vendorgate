import pytest

from vendorgate.agents.common import AgentBudget, BudgetExceededError


def test_token_limit_fails_once_exceeded() -> None:
    budget = AgentBudget(max_llm_calls=5, max_output_tokens=100)
    budget.record(input_tokens=10, output_tokens=60)

    with pytest.raises(BudgetExceededError, match="used 120 output tokens; the limit is 100"):
        budget.record(input_tokens=10, output_tokens=60)
