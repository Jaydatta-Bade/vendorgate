from vendorgate.auth import RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def test_allows_up_to_the_limit_then_says_when_to_retry() -> None:
    clock = Clock()
    limiter = RateLimiter(2, 60, clock=clock)

    assert limiter.acquire("mira") is None
    clock.now += 10
    assert limiter.acquire("mira") is None
    assert limiter.acquire("mira") == 50


def test_window_slides_and_callers_are_counted_apart() -> None:
    clock = Clock()
    limiter = RateLimiter(1, 60, clock=clock)
    limiter.acquire("mira")

    assert limiter.acquire("lena") is None
    clock.now += 60
    assert limiter.acquire("mira") is None
