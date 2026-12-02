# pyright: basic
"""The real NVML access. This is the only module that imports `pynvml`.

`pynvml` (the `nvidia-ml-py` package) has no type stubs, so the untyped calls stay here and
every method gives a typed value. Every `pynvml.NVMLError` becomes `NvmlError`.
"""

from collections.abc import Callable

import pynvml

from yyama.metrics.nvidia import NvmlError

_MILLIWATTS_PER_WATT = 1000.0
# Older bindings give this value instead of None for "not available" (NVML_VALUE_NOT_AVAILABLE).
_NOT_AVAILABLE = 0xFFFFFFFFFFFFFFFF


def _call[T](query: Callable[[], T]) -> T:
    try:
        return query()
    except pynvml.NVMLError as error:
        raise NvmlError(str(error)) from error


def _processes(read: Callable[[object], list[object]], handle: object) -> dict[int, int | None]:
    result: dict[int, int | None] = {}
    for item in _call(lambda: read(handle)):
        used = getattr(item, "usedGpuMemory", None)
        pid = int(getattr(item, "pid"))  # noqa: B009
        # On Windows (WDDM) the driver does not report per-process memory.
        result[pid] = None if used is None or used == _NOT_AVAILABLE else int(used)
    return result


class PynvmlApi:
    """`NvmlApi` on top of the real `pynvml`."""

    def init(self) -> None:
        """Load the driver library and start NVML."""
        _call(pynvml.nvmlInit)

    def shutdown(self) -> None:
        """Release NVML."""
        _call(pynvml.nvmlShutdown)

    def _handle(self, index: int) -> object:
        return _call(lambda: pynvml.nvmlDeviceGetHandleByIndex(index))

    def device_count(self) -> int:
        """Return the number of GPUs."""
        return int(_call(pynvml.nvmlDeviceGetCount))

    def name(self, index: int) -> str:
        """Return the product name of a GPU."""
        handle = self._handle(index)
        return str(_call(lambda: pynvml.nvmlDeviceGetName(handle)))

    def load_percent(self, index: int) -> float:
        """Return the core use of a GPU, 0 to 100."""
        handle = self._handle(index)
        return float(_call(lambda: pynvml.nvmlDeviceGetUtilizationRates(handle)).gpu)

    def memory_bytes(self, index: int) -> tuple[int, int]:
        """Return (used, total) video memory in bytes, as `nvidia-smi` shows them.

        The v1 struct of NVML counts the memory that the driver keeps for itself (`reserved`,
        254 MiB on an RTX 3090) as used. `nvidia-smi` and the Windows counter behind Task
        Manager do not, so the v1 value reads 0.25 GiB too high next to them. The v2 struct
        separates the two, and its `used` agrees with both. A driver or binding without v2
        gets the v1 value: a little high, but there is a number.
        """
        handle = self._handle(index)
        version = getattr(pynvml, "nvmlMemory_v2", None)
        if version is not None:
            try:
                info = pynvml.nvmlDeviceGetMemoryInfo(handle, version=version)
                return int(info.used), int(info.total)
            except pynvml.NVMLError:
                pass
        info = _call(lambda: pynvml.nvmlDeviceGetMemoryInfo(handle))
        return int(info.used), int(info.total)

    def temperature_c(self, index: int) -> float:
        """Return the core temperature in degrees Celsius."""
        handle = self._handle(index)
        kind = pynvml.NVML_TEMPERATURE_GPU
        return float(_call(lambda: pynvml.nvmlDeviceGetTemperature(handle, kind)))

    def power_w(self, index: int) -> float:
        """Return the power draw in watts."""
        handle = self._handle(index)
        milliwatts = _call(lambda: pynvml.nvmlDeviceGetPowerUsage(handle))
        return float(milliwatts) / _MILLIWATTS_PER_WATT

    def compute_processes(self, index: int) -> dict[int, int | None]:
        """Return pid -> bytes of the compute processes. A value is None when not reported."""
        return _processes(pynvml.nvmlDeviceGetComputeRunningProcesses, self._handle(index))

    def graphics_processes(self, index: int) -> dict[int, int | None]:
        """Return pid -> bytes of the graphics processes. A value is None when not reported."""
        return _processes(pynvml.nvmlDeviceGetGraphicsRunningProcesses, self._handle(index))
