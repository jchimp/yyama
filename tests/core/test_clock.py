from datetime import UTC

from tests.support import FakeClock
from yyama.core.clock import SYSTEM_CLOCK, Clock


class TestClock:
    def test_system_clock_gives_utc_time(self) -> None:
        assert SYSTEM_CLOCK.now().tzinfo is UTC
        first = SYSTEM_CLOCK.monotonic()
        assert SYSTEM_CLOCK.monotonic() >= first

    def test_fake_clock_moves_only_when_told(self, fake_clock: FakeClock) -> None:
        clock: Clock = fake_clock
        start, mono = clock.now(), clock.monotonic()
        assert clock.now() == start
        clock.sleep(2.5)
        assert clock.monotonic() == mono + 2.5
        assert (clock.now() - start).total_seconds() == 2.5
        assert fake_clock.sleeps == [2.5]
