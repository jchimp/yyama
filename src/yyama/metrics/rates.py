"""Rates from counters (ported from `rates.ts` of the reference).

What "tokens per second" means here: the tokens that the server processed in the time between
two samples, divided by that time (the wall-clock rate, like the rate of a Prometheus
counter). When no request ran in the interval the rate is 0.0, not None: the server answered
and did nothing. None means "not known": the server did not answer, or there is no earlier
sample. This is the answer of the reference. The speed of the finished requests
(`ServerRates.prompt_speed` and `generation_speed`) is tokens per second of work time and is
None when no request ended in the interval.
"""

from dataclasses import dataclass

from yyama.metrics.llama_server import ServerCounters, ServerSample, generated_tokens_in_flight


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


@dataclass(frozen=True)
class ServerRates:
    """The rates of one server between two samples. None means "not known".

    Attributes:
        prompt_tokens_per_second: Prompt tokens processed per second of wall-clock time.
            0.0 when no prompt was processed in the interval.
        generated_tokens_per_second: Tokens generated per second of wall-clock time,
            including the tokens of requests that are still running. 0.0 when none were.
        prompt_speed: Prompt tokens per second of prompt-processing time, over the requests
            that ended in the interval. None when none did. The speed of the model, not the
            load of the server.
        generation_speed: The same for generation.
    """

    prompt_tokens_per_second: float | None = None
    generated_tokens_per_second: float | None = None
    prompt_speed: float | None = None
    generation_speed: float | None = None


NO_RATES = ServerRates()


@dataclass(frozen=True)
class RateState:
    """What `compute_rates` keeps from the sample before.

    Attributes:
        timestamp: Time of that sample.
        counters: Its counters.
        generated_live_tokens: Highest live total of generated tokens that a rate was
            calculated from: the counter of the ended requests plus the tokens of the
            running ones.
    """

    timestamp: float
    counters: ServerCounters
    generated_live_tokens: float | None


def _speed(tokens: float | None, seconds: float | None) -> float | None:
    if tokens is not None and seconds is not None and tokens > 0 and seconds > 0:
        return tokens / seconds
    return None


def compute_rates(
    previous: RateState | None, sample: ServerSample
) -> tuple[ServerRates, RateState | None]:
    """Calculate the token rates of one server from two samples.

    The server adds the generated tokens of a request to its counter only when the request
    ends: during a generation of 8 seconds the counter stays the same and then grows by 5000
    in one step. A rate from the counter alone is 0 and then one very high value. So the
    generated rate uses a live total: the counter plus `n_decoded` of each busy slot.

    The counter and the slots are two requests. When a request ends between them, the live
    total of this sample is lower than the one before, although no counter went back. The
    rate is then 0 for this sample and the old total is kept, so the next sample gives the
    growth of both intervals and no token is counted twice or lost.

    Args:
        previous: The state from the sample before, or None for the first sample.
        sample: The new sample.

    Returns:
        The rates, and the state to give to the next call. The state is None when the sample
        has no counters, so the sample after it starts again.
    """
    if not sample.available:
        return NO_RATES, None
    counters = sample.counters
    in_flight = generated_tokens_in_flight(sample.slots)
    live = (
        None
        if counters.generated_tokens_total is None
        else counters.generated_tokens_total + (in_flight or 0)
    )
    fresh = RateState(sample.timestamp, counters, live)
    if previous is None:
        return NO_RATES, fresh
    elapsed = sample.timestamp - previous.timestamp
    if elapsed <= 0:
        # The clock did not move. Keep the old state so the next sample has a base.
        return NO_RATES, previous

    generated_delta: float | None = None
    live_base = live
    before = previous.generated_live_tokens
    if live is not None and before is not None:
        restarted = (counters.generated_tokens_total or 0) < (
            previous.counters.generated_tokens_total or 0
        )
        if restarted:
            generated_delta = live
        elif live < before:
            generated_delta = 0.0
            live_base = before
        else:
            generated_delta = live - before

    prompt_delta = counter_delta(
        previous.counters.prompt_tokens_total, counters.prompt_tokens_total
    )
    rates = ServerRates(
        prompt_tokens_per_second=per_second(prompt_delta, elapsed),
        generated_tokens_per_second=per_second(generated_delta, elapsed),
        prompt_speed=_speed(
            prompt_delta,
            counter_delta(previous.counters.prompt_seconds_total, counters.prompt_seconds_total),
        ),
        generation_speed=_speed(
            counter_delta(
                previous.counters.generated_tokens_total, counters.generated_tokens_total
            ),
            counter_delta(
                previous.counters.generated_seconds_total, counters.generated_seconds_total
            ),
        ),
    )
    return rates, RateState(sample.timestamp, counters, live_base)
