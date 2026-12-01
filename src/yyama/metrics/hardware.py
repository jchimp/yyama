"""One hardware sample: CPU, RAM and NVIDIA GPUs."""

import threading
import time
from dataclasses import dataclass

from yyama.metrics.nvidia import NvidiaReader
from yyama.metrics.system import CpuUseMeter, PsutilApi, SystemApi, read_cpu_temperature
from yyama.metrics.types import HardwareSample


@dataclass(frozen=True)
class HardwareReaders:
    """The readers that `sample_hardware` uses. They keep state between samples.

    Attributes:
        system: Source of memory and temperature data, and of process data.
        cpu_meter: CPU use meter, which knows if it has a first reading.
        gpu: Reader of NVIDIA GPUs.
    """

    system: SystemApi
    cpu_meter: CpuUseMeter
    gpu: NvidiaReader


_default: HardwareReaders | None = None
_default_lock = threading.Lock()


def default_readers() -> HardwareReaders:
    """Return the readers of this process, made at the first call (real `psutil` and NVML)."""
    global _default
    with _default_lock:
        if _default is None:
            # Imported here so a caller that gives its own readers never loads `pynvml`.
            from yyama.metrics.nvml_api import PynvmlApi

            system = PsutilApi()
            _default = HardwareReaders(system, CpuUseMeter(system), NvidiaReader(PynvmlApi()))
        return _default


def shutdown_hardware() -> None:
    """Release NVML. Call it when the application ends. A later sample starts it again."""
    with _default_lock:
        readers = _default
    if readers is not None:
        readers.gpu.close()


def sample_hardware(readers: HardwareReaders | None = None) -> HardwareSample:
    """Read CPU, RAM and GPUs once.

    Safe to call every second from a worker thread. The first call of a reader gives
    `cpu_percent` None. It does not raise for a missing sensor or a missing GPU.

    Args:
        readers: Readers to use. None means the readers of this process.

    Returns:
        The sample.
    """
    active = readers or default_readers()
    memory = active.system.memory()
    return HardwareSample(
        timestamp=time.time(),
        cpu_percent=active.cpu_meter.read(),
        ram_used_bytes=memory.used,
        ram_total_bytes=memory.total,
        cpu_temperature_c=read_cpu_temperature(active.system),
        gpus=active.gpu.sample(),
    )
