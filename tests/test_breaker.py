"""T2.5: the circuit breaker on its own, with a fake clock (a number the test moves forward)."""
import pytest

from researchops.llm.breaker import CircuitBreaker, CircuitOpen


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def fail(breaker, times):
    for _ in range(times):
        breaker.on_failure()


def test_walks_closed_open_half_open_open_closed():
    # Acceptance (T2.5).
    clock = FakeClock()
    b = CircuitBreaker(failure_threshold=5, reset_after_s=30.0, clock=clock)
    assert b.state == "closed"
    b.before_call()                              # closed: calls go through

    fail(b, 5)                                   # 5 failed calls -> open
    assert b.state == "open"
    with pytest.raises(CircuitOpen):
        b.before_call()                          # open: fail fast, no request sent

    clock.now += 29.9
    assert b.state == "open"                     # cool-down not over yet
    clock.now += 0.1
    assert b.state == "half_open"                # 30 s later: one trial allowed
    b.before_call()

    b.on_failure()                               # trial fails -> open again
    assert b.state == "open"
    clock.now += 29.0
    assert b.state == "open"                     # the cool-down restarted at the failure

    clock.now += 1.0
    assert b.state == "half_open"
    b.on_success()                               # trial succeeds -> closed
    assert b.state == "closed" and b.failures == 0


def test_stays_closed_below_threshold_and_success_resets_count():
    b = CircuitBreaker(failure_threshold=5, clock=FakeClock())
    fail(b, 4)
    assert b.state == "closed" and b.failures == 4
    b.on_success()
    assert b.failures == 0
    fail(b, 4)
    assert b.state == "closed"                   # 4 + 4 with a success between: never 5 in a row
