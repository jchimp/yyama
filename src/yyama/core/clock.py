"""The clock, as a parameter.

A function that waits, measures time or stores a timestamp gets a `Clock`, so that a test can
give a fake one and does not sleep.
"""

import time
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    """Time functions that code gets as a parameter."""

    def now(self) -> datetime:
        """The current date and time, in UTC, with the time zone set."""
        ...

    def monotonic(self) -> float:
        """Seconds from an unknown start. Use it for durations; it never goes back."""
        ...

    def sleep(self, seconds: float) -> None:
        """Wait."""
        ...


class SystemClock:
    """The real clock."""

    def now(self) -> datetime:
        """The current date and time, in UTC."""
        return datetime.now(UTC)

    def monotonic(self) -> float:
        """Seconds from an unknown start."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        """Wait."""
        time.sleep(seconds)


SYSTEM_CLOCK: Clock = SystemClock()
