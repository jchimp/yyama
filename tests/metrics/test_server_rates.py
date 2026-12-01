from yyama.metrics.llama_server import ServerCounters, ServerSample, SlotStats
from yyama.metrics.rates import NO_RATES, RateState, ServerRates, compute_rates

type Reading = tuple[ServerCounters | None, tuple[SlotStats, ...] | None]


def _counters(**values: float) -> ServerCounters:
    base = {
        "prompt_tokens_total": 0.0,
        "prompt_seconds_total": 0.0,
        "generated_tokens_total": 0.0,
        "generated_seconds_total": 0.0,
        "requests_processing": 0.0,
    }
    return ServerCounters(**{**base, **values})


def _busy(generated: int) -> tuple[SlotStats, ...]:
    return (SlotStats(id=0, is_processing=True, generated_tokens=generated),)


def _run(readings: list[Reading]) -> list[ServerRates]:
    """Run readings one second apart. None counters mean a server that did not answer."""
    state: RateState | None = None
    result: list[ServerRates] = []
    for index, (counters, slots) in enumerate(readings):
        sample = (
            ServerSample(float(index), ServerCounters(), reason="no answer")
            if counters is None
            else ServerSample(float(index), counters, slots)
        )
        rates, state = compute_rates(state, sample)
        result.append(rates)
    return result


def test_first_sample_has_no_rate() -> None:
    [first] = _run([(_counters(), ())])

    assert first == NO_RATES


def test_an_idle_server_has_a_rate_of_zero_not_none() -> None:
    rates = _run([(_counters(prompt_tokens_total=45), ()), (_counters(prompt_tokens_total=45), ())])

    assert rates[1].prompt_tokens_per_second == 0.0
    assert rates[1].generated_tokens_per_second == 0.0
    # No request ended, so there is no speed of ended requests.
    assert rates[1].prompt_speed is None
    assert rates[1].generation_speed is None


def test_generated_rate_is_live_while_the_counter_does_not_move() -> None:
    # The real behavior: `tokens_predicted_total` stays the same during the request.
    rates = _run(
        [
            (_counters(), _busy(289)),
            (_counters(), _busy(934)),
            (_counters(), _busy(1579)),
        ]
    )

    assert rates[1].generated_tokens_per_second == 645
    assert rates[2].generated_tokens_per_second == 645


def test_the_end_of_a_request_does_not_count_its_tokens_twice() -> None:
    # The request ends: the counter holds its tokens, the slots are idle.
    rates = _run(
        [
            (_counters(), _busy(1000)),
            (_counters(), _busy(1600)),
            (_counters(generated_tokens_total=1700, generated_seconds_total=2.0), _busy(0)),
        ]
    )

    assert rates[1].generated_tokens_per_second == 600
    assert rates[2].generated_tokens_per_second == 100
    assert rates[2].generation_speed == 850


def test_a_request_that_ends_between_the_two_reads_gives_zero_then_catches_up() -> None:
    # Counter read before the end, slots read after it: the tokens are in neither value.
    rates = _run(
        [
            (_counters(), _busy(1000)),
            (_counters(), _busy(0)),
            (_counters(generated_tokens_total=1500), ()),
        ]
    )

    assert rates[1].generated_tokens_per_second == 0
    assert rates[2].generated_tokens_per_second == 500


def test_a_counter_reset_uses_the_new_value() -> None:
    rates = _run(
        [
            (_counters(prompt_tokens_total=500, generated_tokens_total=5000), ()),
            (_counters(prompt_tokens_total=30, generated_tokens_total=200), ()),
        ]
    )

    assert rates[1].prompt_tokens_per_second == 30
    assert rates[1].generated_tokens_per_second == 200


def test_prompt_speed_is_tokens_per_work_second() -> None:
    rates = _run(
        [
            (_counters(), ()),
            (_counters(prompt_tokens_total=100, prompt_seconds_total=0.25), ()),
        ]
    )

    assert rates[1].prompt_tokens_per_second == 100
    assert rates[1].prompt_speed == 400


def test_a_missing_sample_gives_no_rate_and_the_next_sample_starts_again() -> None:
    rates = _run(
        [
            (_counters(), ()),
            (None, None),
            (_counters(prompt_tokens_total=10), ()),
        ]
    )

    assert rates[1] == NO_RATES
    assert rates[2] == NO_RATES


def test_a_clock_that_does_not_move_keeps_the_old_base() -> None:
    first, state = compute_rates(None, ServerSample(5.0, _counters(), ()))
    assert first == NO_RATES
    same, kept = compute_rates(state, ServerSample(5.0, _counters(prompt_tokens_total=9), ()))
    later, _ = compute_rates(kept, ServerSample(6.0, _counters(prompt_tokens_total=9), ()))

    assert same == NO_RATES
    assert later.prompt_tokens_per_second == 9
