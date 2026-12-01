import pytest

from yyama.metrics.rates import counter_delta, counter_rate, per_second


def test_counter_delta_is_the_growth() -> None:
    assert counter_delta(100, 150) == 50
    assert counter_delta(100, 100) == 0


def test_counter_delta_is_the_new_value_after_a_restart() -> None:
    assert counter_delta(5000, 300) == 300
    assert counter_delta(5000, 0) == 0


def test_counter_delta_is_none_when_a_reading_is_missing() -> None:
    assert counter_delta(None, 5) is None
    assert counter_delta(5, None) is None


def test_per_second_divides_by_the_time() -> None:
    assert per_second(300, 0.5) == 600
    assert per_second(0, 1) == 0


@pytest.mark.parametrize(("delta", "elapsed"), [(300, 0), (300, -5), (None, 1)])
def test_per_second_is_none_without_time_or_growth(delta: float | None, elapsed: float) -> None:
    assert per_second(delta, elapsed) is None


def test_counter_rate_uses_the_real_time_between_readings() -> None:
    assert counter_rate(0, 1000, 10.0, 12.5) == 400


def test_counter_rate_handles_a_reset() -> None:
    assert counter_rate(900, 20, 0.0, 1.0) == 20


def test_counter_rate_is_none_when_the_clock_did_not_move() -> None:
    assert counter_rate(0, 10, 5.0, 5.0) is None
