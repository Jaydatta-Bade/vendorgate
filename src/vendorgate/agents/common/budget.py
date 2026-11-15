"""Per-review limits on LLM calls and output tokens.

Time is limited separately by the executor's deadline. Exceeding a budget
fails the review; partial results are never returned.
"""

from dataclasses import dataclass, field


class BudgetExceededError(Exception):
    """A review used more LLM calls or tokens than it was allowed."""


@dataclass(slots=True)
class AgentBudget:
    """Spending tracker for one review."""

    max_llm_calls: int
    max_output_tokens: int
    llm_calls: int = field(default=0, init=False)
    input_tokens: int = field(default=0, init=False)
    output_tokens: int = field(default=0, init=False)

    def before_call(self) -> None:
        """Refuse a call that would exceed the call limit."""
        if self.llm_calls >= self.max_llm_calls:
            raise BudgetExceededError(f"LLM call limit of {self.max_llm_calls} reached")

    def record(self, *, input_tokens: int, output_tokens: int) -> None:
        """Count a finished call; fail if the output-token limit is now exceeded."""
        self.llm_calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        if self.output_tokens > self.max_output_tokens:
            raise BudgetExceededError(
                f"used {self.output_tokens} output tokens; the limit is {self.max_output_tokens}"
            )
