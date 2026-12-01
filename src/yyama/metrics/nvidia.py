"""NVIDIA GPU data through NVML.

All access to NVML goes through `NvmlApi`. The real implementation is in `nvml_api.py`, the
only module that imports `pynvml`. A machine with no NVIDIA driver and no GPU gives an empty
list and never an exception: a missing sensor is not an error (PRD 4.6).
"""

import contextlib
import threading
from collections.abc import Callable
from typing import Protocol

from yyama.metrics.types import GpuSample


class NvmlError(Exception):
    """An NVML call failed: no driver, no permission, or the sensor does not exist."""


class NvmlApi(Protocol):
    """The NVML calls that this module uses. Each one raises `NvmlError` when it fails."""

    def init(self) -> None:
        """Load the driver library and start NVML."""
        ...

    def shutdown(self) -> None:
        """Release NVML."""
        ...

    def device_count(self) -> int:
        """Return the number of GPUs."""
        ...

    def name(self, index: int) -> str:
        """Return the product name of a GPU."""
        ...

    def load_percent(self, index: int) -> float:
        """Return the core use of a GPU, 0 to 100."""
        ...

    def memory_bytes(self, index: int) -> tuple[int, int]:
        """Return (used, total) video memory in bytes."""
        ...

    def temperature_c(self, index: int) -> float:
        """Return the core temperature in degrees Celsius."""
        ...

    def power_w(self, index: int) -> float:
        """Return the power draw in watts."""
        ...

    def compute_processes(self, index: int) -> dict[int, int | None]:
        """Return pid -> bytes of the compute processes. A value is None when not reported."""
        ...

    def graphics_processes(self, index: int) -> dict[int, int | None]:
        """Return pid -> bytes of the graphics processes. A value is None when not reported."""
        ...


def _try[T](query: Callable[[], T]) -> T | None:
    """Run one NVML query; a failure gives None for this value only."""
    try:
        return query()
    except NvmlError:
        return None


def merge_processes(
    compute: dict[int, int | None] | None, graphics: dict[int, int | None] | None
) -> dict[int, int | None] | None:
    """Join the compute and the graphics process lists of one GPU.

    A process can be in both lists. Then the larger known value wins, and the value is None
    only when neither list knows it.

    Args:
        compute: Compute list, or None when the query failed.
        graphics: Graphics list, or None when the query failed.

    Returns:
        The merged mapping, or None when both queries failed.
    """
    if compute is None and graphics is None:
        return None
    merged: dict[int, int | None] = {}
    for source in (compute or {}, graphics or {}):
        for pid, used in source.items():
            known = merged.get(pid)
            if pid not in merged or (used is not None and (known is None or used > known)):
                merged[pid] = used
    return merged


class NvidiaReader:
    """Reads all NVIDIA GPUs. NVML starts at the first `sample` call, and only once."""

    def __init__(self, api: NvmlApi) -> None:
        """Make a reader. It does not touch NVML until `sample` is called.

        Args:
            api: The NVML access, real or fake.
        """
        self._api = api
        self._lock = threading.Lock()
        self._started = False
        self._count = 0
        self._names: dict[int, str] = {}

    def _start(self) -> None:
        # A failed start is remembered too: a machine with no driver is not asked each second.
        if self._started:
            return
        self._started = True
        try:
            self._api.init()
            self._count = self._api.device_count()
        except NvmlError:
            self._count = 0

    def sample(self) -> tuple[GpuSample, ...]:
        """Read every GPU. Empty when there is no NVIDIA driver or no GPU.

        Returns:
            One `GpuSample` per GPU. A value that one NVML query could not give is None.
        """
        with self._lock:
            self._start()
            count = self._count
        return tuple(self._sample_one(index) for index in range(count))

    def _sample_one(self, index: int) -> GpuSample:
        api = self._api
        memory = _try(lambda: api.memory_bytes(index))
        name = self._names.get(index) or _try(lambda: api.name(index))
        if name:
            self._names[index] = name
        return GpuSample(
            index=index,
            name=name,
            load_percent=_try(lambda: api.load_percent(index)),
            vram_used_bytes=memory[0] if memory else None,
            vram_total_bytes=memory[1] if memory else None,
            temperature_c=_try(lambda: api.temperature_c(index)),
            power_w=_try(lambda: api.power_w(index)),
            process_vram=merge_processes(
                _try(lambda: api.compute_processes(index)),
                _try(lambda: api.graphics_processes(index)),
            ),
        )

    def close(self) -> None:
        """Release NVML. A later `sample` starts it again."""
        with self._lock:
            if self._started and self._count > 0:
                with contextlib.suppress(NvmlError):
                    self._api.shutdown()
            self._started = False
            self._count = 0
            self._names.clear()
