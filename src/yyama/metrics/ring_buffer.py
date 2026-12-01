"""Fixed-size history for chart series."""

import threading
from collections import deque

# PRD 5.2: 5 minutes at one sample per second.
DEFAULT_CAPACITY = 300


class RingBuffer[T]:
    """A list with a fixed largest length. A new item replaces the oldest one when full.

    A sampler thread can `push` while the interface thread reads.
    """

    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        """Make an empty buffer.

        Args:
            capacity: Largest number of items to keep.

        Raises:
            ValueError: When the capacity is not an integer of 1 or more.
        """
        if isinstance(capacity, bool) or capacity < 1:
            raise ValueError(f"The capacity must be an integer of 1 or more, but it is {capacity}.")
        self._items: deque[T] = deque(maxlen=capacity)
        self._capacity = capacity
        self._lock = threading.Lock()

    @property
    def capacity(self) -> int:
        """Largest number of items to keep."""
        return self._capacity

    def __len__(self) -> int:
        return len(self._items)

    def push(self, item: T) -> None:
        """Add an item as the newest one.

        Args:
            item: The item. None is a real item (a sample with a missing value).
        """
        with self._lock:
            self._items.append(item)

    def to_list(self) -> list[T]:
        """Return a new list, oldest item first."""
        with self._lock:
            return list(self._items)

    def last(self) -> T | None:
        """Return the newest item, or None when the buffer is empty."""
        with self._lock:
            return self._items[-1] if self._items else None

    def clear(self) -> None:
        """Remove all items."""
        with self._lock:
            self._items.clear()
