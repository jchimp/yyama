"""Fake of `HardwareService`. The Dashboard screen (ROADMAP row 11) adds to it."""

from yyama.metrics.types import HardwareSample


class FakeHardware:
    """Gives the samples of `samples` in turn, then the last one again."""

    def __init__(self) -> None:
        self.samples: list[HardwareSample] = [HardwareSample(timestamp=0.0)]
        self.calls = 0
        self.shut_down = False

    def sample(self) -> HardwareSample:
        index = min(self.calls, len(self.samples) - 1)
        self.calls += 1
        return self.samples[index]

    def shutdown(self) -> None:
        self.shut_down = True
