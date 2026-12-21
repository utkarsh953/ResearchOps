# src/researchops/llm/breaker.py
import time


class CircuitOpen(Exception):
    """The provider/model is failing; fail fast instead of piling up retries."""


class CircuitBreaker:
    """closed -> (N failures) -> open -> (cool-down) -> half_open -> 1 trial call.
    Trial succeeds -> closed. Trial fails -> open again."""

    def __init__(self, failure_threshold: int = 5, reset_after_s: float = 30.0,
                 clock=time.monotonic):
        self.threshold, self.reset_after, self.clock = failure_threshold, reset_after_s, clock
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if self.clock() - self.opened_at >= self.reset_after:
            return "half_open"
        return "open"

    def before_call(self) -> None:
        if self.state == "open":
            raise CircuitOpen("circuit open")

    def on_success(self) -> None:
        self.failures, self.opened_at = 0, None

    def on_failure(self) -> None:
        self.failures += 1
        if self.state == "half_open" or self.failures >= self.threshold:
            self.opened_at = self.clock()   # (re)open and restart the cool-down
