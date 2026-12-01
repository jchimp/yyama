"""CPU, RAM and process memory through `psutil`."""

import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, cast

import psutil

# Kernel drivers of CPU sensors on Linux: Intel, AMD (two drivers), and ARM boards.
_CPU_SENSOR_NAMES = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal")
# Labels of the sensor for the whole CPU package, which is the value a user expects.
_PACKAGE_LABELS = ("Package id 0", "Tctl", "Tdie")
# A sensor that is not connected reads far outside what a CPU can have.
_PLAUSIBLE_MIN_C = -50.0
_PLAUSIBLE_MAX_C = 150.0


@dataclass(frozen=True)
class MemoryReading:
    """System memory in bytes.

    Attributes:
        used: Total minus available, so cache that the system can free does not count.
        total: Installed memory that the system can use.
    """

    used: int
    total: int


@dataclass(frozen=True)
class TemperatureReading:
    """One temperature sensor of `psutil`.

    Attributes:
        chip: Name of the sensor chip (the driver), for example "coretemp".
        label: Name of the sensor on the chip. Empty when it has none.
        current_c: Temperature in degrees Celsius.
    """

    chip: str
    label: str
    current_c: float


class SystemApi(Protocol):
    """The part of `psutil` that this module uses. Tests give a fake."""

    def cpu_percent(self) -> float:
        """Return CPU use since the call before (0.0 for the first call)."""
        ...

    def memory(self) -> MemoryReading:
        """Return the system memory."""
        ...

    def temperatures(self) -> Sequence[TemperatureReading]:
        """Return all temperature sensors. Empty when the platform has none."""
        ...

    def process_rss(self, pid: int) -> int | None:
        """Return the resident memory of a process in bytes, or None when it is not readable."""
        ...


class PsutilApi:
    """`SystemApi` on top of the real `psutil`."""

    def cpu_percent(self) -> float:
        """Return CPU use since the call before (0.0 for the first call)."""
        return psutil.cpu_percent(interval=None)

    def memory(self) -> MemoryReading:
        """Return the system memory."""
        info = psutil.virtual_memory()
        return MemoryReading(used=info.total - info.available, total=info.total)

    def temperatures(self) -> Sequence[TemperatureReading]:
        """Return all temperature sensors. Empty on Windows and macOS."""
        # `sensors_temperatures` does not exist on Windows, so it is looked up by name.
        read = cast(
            "Callable[[], Mapping[str, Sequence[tuple[str, float]]]] | None",
            getattr(psutil, "sensors_temperatures", None),
        )
        if read is None:
            return ()
        try:
            chips = read()
        except (OSError, psutil.Error):
            return ()
        return tuple(
            TemperatureReading(chip=chip, label=entry[0], current_c=float(entry[1]))
            for chip, entries in chips.items()
            for entry in entries
        )

    def process_rss(self, pid: int) -> int | None:
        """Return the resident memory of a process in bytes, or None when it is not readable."""
        try:
            return int(psutil.Process(pid).memory_info().rss)
        except (psutil.Error, OSError):
            # The process ended, or it belongs to another user.
            return None


class CpuUseMeter:
    """CPU use that handles the first reading.

    `psutil.cpu_percent` gives the mean since the call before, and its first call gives a
    meaningless 0.0. This meter turns that first call into None.
    """

    def __init__(self, api: SystemApi) -> None:
        """Make a meter. The first `read` call only starts the measurement.

        Args:
            api: Source of the CPU counter.
        """
        self._api = api
        self._primed = False
        self._lock = threading.Lock()

    def read(self) -> float | None:
        """Return CPU use in percent since the last call, or None for the first call."""
        with self._lock:
            value = self._api.cpu_percent()
            if not self._primed:
                self._primed = True
                return None
        return min(100.0, max(0.0, value))


def pick_cpu_temperature(readings: Iterable[TemperatureReading]) -> float | None:
    """Choose the CPU package temperature from a list of sensors.

    Args:
        readings: All sensors of the machine.

    Returns:
        The package sensor of a known CPU chip, else the first sensor of such a chip, else
        None. A value outside -50 to 150 degrees is treated as a broken sensor.
    """
    cpu = [
        r
        for r in readings
        if r.chip in _CPU_SENSOR_NAMES and _PLAUSIBLE_MIN_C < r.current_c < _PLAUSIBLE_MAX_C
    ]
    for reading in cpu:
        if reading.label in _PACKAGE_LABELS:
            return reading.current_c
    return cpu[0].current_c if cpu else None


def read_cpu_temperature(api: SystemApi) -> float | None:
    """Return the CPU temperature in degrees Celsius, or None when no sensor gives it.

    Args:
        api: Source of the sensors.
    """
    return pick_cpu_temperature(api.temperatures())


def read_process_rss(api: SystemApi, pids: Iterable[int]) -> dict[int, int]:
    """Return the resident memory in bytes of each process that can be read.

    Args:
        api: Source of process data.
        pids: Process ids to read.

    Returns:
        A mapping from pid to bytes. A process that ended or cannot be read is left out.
    """
    result: dict[int, int] = {}
    for pid in pids:
        rss = api.process_rss(pid)
        if rss is not None:
            result[pid] = rss
    return result
