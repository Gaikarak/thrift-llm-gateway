"""Circuit breaker: closed -> (N consecutive failures) -> open -> (cooldown) -> half-open -> (1 probe) -> closed|open."""
import time


class CircuitBreaker:
    def __init__(self, threshold=3, cooldown_s=30.0, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown_s, clock
        self.fails, self.opened_at, self.probing = 0, None, False

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if self.clock() - self.opened_at >= self.cooldown else "open"

    def allow(self) -> bool:
        s = self.state
        if s == "closed":
            return True
        if s == "half_open" and not self.probing:
            self.probing = True                    # exactly one probe at a time
            return True
        return False

    def success(self):
        self.fails, self.opened_at, self.probing = 0, None, False

    def failure(self):
        self.probing = False
        self.fails += 1
        if self.fails >= self.threshold or self.opened_at is not None:
            self.opened_at = self.clock()
