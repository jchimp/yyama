import pytest

from yyama.metrics.ring_buffer import DEFAULT_CAPACITY, RingBuffer


def test_default_capacity_is_five_minutes_at_one_per_second() -> None:
    assert RingBuffer[int]().capacity == DEFAULT_CAPACITY == 300


def test_empty_at_first() -> None:
    buffer = RingBuffer[int](3)
    assert len(buffer) == 0
    assert buffer.to_list() == []
    assert buffer.last() is None


def test_keeps_order_while_not_full() -> None:
    buffer = RingBuffer[int](3)
    buffer.push(1)
    buffer.push(2)
    assert buffer.to_list() == [1, 2]
    assert buffer.last() == 2


def test_replaces_the_oldest_when_full() -> None:
    buffer = RingBuffer[int](3)
    for value in range(1, 9):
        buffer.push(value)
    assert buffer.to_list() == [6, 7, 8]
    assert len(buffer) == 3


def test_none_is_a_real_item() -> None:
    buffer = RingBuffer[int | None](2)
    buffer.push(None)
    buffer.push(4)
    assert buffer.to_list() == [None, 4]


def test_returns_a_copy_and_clears() -> None:
    buffer = RingBuffer[int](2)
    buffer.push(1)
    buffer.to_list().append(99)
    assert buffer.to_list() == [1]
    buffer.clear()
    assert buffer.to_list() == []


@pytest.mark.parametrize("capacity", [0, -1])
def test_rejects_a_capacity_below_one(capacity: int) -> None:
    with pytest.raises(ValueError, match="capacity"):
        RingBuffer[int](capacity)
