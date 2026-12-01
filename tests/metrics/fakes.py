"""Fake NVML and fake psutil access for the tests of this feature."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from yyama.metrics.nvidia import NvmlError
from yyama.metrics.system import MemoryReading, TemperatureReading


@dataclass
class FakeSystem:
    cpu_values: list[float] = field(default_factory=lambda: [0.0, 37.5])
    sensors: Sequence[TemperatureReading] = ()
    rss: dict[int, int] = field(default_factory=dict)

    def cpu_percent(self) -> float:
        return self.cpu_values.pop(0)

    def memory(self) -> MemoryReading:
        return MemoryReading(used=1, total=2)

    def temperatures(self) -> Sequence[TemperatureReading]:
        return self.sensors

    def process_rss(self, pid: int) -> int | None:
        return self.rss.get(pid)


class FakeNvml:
    def __init__(
        self,
        *,
        count: int = 1,
        init_error: bool = False,
        failing: frozenset[str] = frozenset(),
        compute: dict[int, int | None] | None = None,
        graphics: dict[int, int | None] | None = None,
    ) -> None:
        self.count = count
        self.init_error = init_error
        self.failing = failing
        self.compute = compute or {}
        self.graphics = graphics or {}
        self.calls: list[str] = []

    def _check(self, what: str) -> None:
        self.calls.append(what)
        if what in self.failing:
            raise NvmlError("not supported")

    def init(self) -> None:
        self._check("init")
        if self.init_error:
            raise NvmlError("driver not loaded")

    def shutdown(self) -> None:
        self._check("shutdown")

    def device_count(self) -> int:
        self._check("device_count")
        return self.count

    def name(self, index: int) -> str:
        self._check("name")
        return f"GPU {index}"

    def load_percent(self, index: int) -> float:
        self._check("load")
        return 12.0

    def memory_bytes(self, index: int) -> tuple[int, int]:
        self._check("memory")
        return 100, 1000

    def temperature_c(self, index: int) -> float:
        self._check("temperature")
        return 61.0

    def power_w(self, index: int) -> float:
        self._check("power")
        return 150.5

    def compute_processes(self, index: int) -> dict[int, int | None]:
        self._check("compute")
        return self.compute

    def graphics_processes(self, index: int) -> dict[int, int | None]:
        self._check("graphics")
        return self.graphics
