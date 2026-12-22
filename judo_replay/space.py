"""Recording throughput and remaining capacity for tracks sharing a drive."""
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    timestamp: float
    free: int
    bytes_per_second: float | None


class WriteMeter:
    """One per active writer. Only the immutable latest reading crosses threads."""
    def __init__(self):
        self.history = deque()
        self.reading = None

    def sample(self, now, size, free):
        self.history.append((now, size))
        while len(self.history) > 1 and self.history[0][0] < now - 30:
            self.history.popleft()
        start, previous = self.history[0]
        rate = (size - previous) / (now - start) if now > start and size > previous else None
        self.reading = Reading(now, free, rate)


@dataclass(frozen=True)
class Estimate:
    free: int
    bytes_per_second: float
    seconds_left: float


def estimate(readings, now, reserve):
    # Avoid displaying the single-camera rate while the other one warms up.
    if not readings or any(r is None or not r.bytes_per_second or now - r.timestamp > 3
                           for r in readings):
        return None
    free = max(readings, key=lambda r: r.timestamp).free
    rate = sum(r.bytes_per_second for r in readings)
    return Estimate(free, rate, max(0, free - reserve) / rate)


def size_text(value):
    return f"{value / 1e9:.2f} GB" if value >= 1e8 else f"{value / 1e6:.1f} MB"


def remaining_text(seconds):
    minutes = int(seconds // 60)
    if not minutes:
        return "<1 min"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02} min"
