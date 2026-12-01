"""Rates from counters (ported from `rates.ts` of the reference)."""


def counter_delta(previous: float | None, current: float | None) -> float | None:
    """Return how much a counter grew between two readings.

    A counter only grows while its source runs and starts again at 0 when the source restarts.
    A value below the value before means a restart, and the growth since then is the new value
    (the rule that Prometheus uses).

    Args:
        previous: The reading before, or None when it is missing.
        current: The reading now, or None when it is missing.

    Returns:
        The growth, or None when a reading is missing.
    """
    if previous is None or current is None:
        return None
    return current if current < previous else current - previous


def per_second(delta: float | None, elapsed_seconds: float) -> float | None:
    """Convert growth over a time to a rate per second.

    Args:
        delta: The growth, or None when it is not known.
        elapsed_seconds: The time between the two readings.

    Returns:
        The rate, or None when the growth is not known or no time passed.
    """
    if delta is None or elapsed_seconds <= 0:
        return None
    return delta / elapsed_seconds


def counter_rate(
    previous: float | None,
    current: float | None,
    previous_time: float,
    current_time: float,
) -> float | None:
    """Return the rate per second of a counter between two timestamped readings.

    Args:
        previous: The reading before, or None.
        current: The reading now, or None.
        previous_time: Time of the reading before, in seconds.
        current_time: Time of the reading now, in seconds.

    Returns:
        The rate per second, or None when a reading is missing or the clock did not move
        forward.
    """
    return per_second(counter_delta(previous, current), current_time - previous_time)
