"""Per-caller sliding-window rate limit, kept in process memory.

Enough for the single instance the orchestrator runs as (ADR-0012); several
instances would need a shared store such as Postgres or Redis.
"""

import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    """Allows `limit` events per `window_s` seconds for each key."""

    def __init__(
        self, limit: int, window_s: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_s
        self._clock = clock
        self._events: dict[str, deque[float]] = {}

    def acquire(self, key: str) -> float | None:
        """Record an event for `key` if allowed.

        Returns:
            None when allowed, otherwise the seconds until the next event
            would be.
        """
        now = self._clock()
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - self._window:
            events.popleft()
        if len(events) >= self._limit:
            return events[0] + self._window - now
        events.append(now)
        return None
