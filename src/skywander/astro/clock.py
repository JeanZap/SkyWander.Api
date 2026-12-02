"""Time sources. The application never reads the system clock directly."""

import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def utc(self) -> datetime: ...

    def monotonic(self) -> float: ...


class SystemClock:
    def utc(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()


class FakeClock:
    """Deterministic clock for tests and simulation."""

    def __init__(self, start: datetime) -> None:
        self._start = start
        self._elapsed = 0.0

    def utc(self) -> datetime:
        return self._start + timedelta(seconds=self._elapsed)

    def monotonic(self) -> float:
        return self._elapsed

    def advance(self, seconds: float) -> None:
        self._elapsed += seconds
