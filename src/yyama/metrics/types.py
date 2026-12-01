"""Data of one hardware sample (PRD 4.6).

Every value that a machine may not give is `X | None`; the display layer prints `n/a`. A value
is never `NaN` and never `0` as a stand-in. Memory sizes are in bytes, so a display layer
chooses its own unit.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class GpuSample:
    """One NVIDIA GPU at one moment.

    Attributes:
        index: NVML index of the GPU, from 0 (the same as in `nvidia-smi`).
        name: Product name, for example "NVIDIA GeForce RTX 3090".
        load_percent: GPU core use, 0 to 100.
        vram_used_bytes: Video memory in use, for the whole GPU.
        vram_total_bytes: Video memory of the GPU.
        temperature_c: GPU core temperature in degrees Celsius.
        power_w: Power draw of the whole card, in watts.
        process_vram: Video memory per process id, in bytes. A pid with a value of None is
            using the GPU but the driver does not say how much (the normal case on Windows with
            the WDDM driver model). The mapping itself is None when the driver gave no process
            list at all.
    """

    index: int
    name: str | None = None
    load_percent: float | None = None
    vram_used_bytes: int | None = None
    vram_total_bytes: int | None = None
    temperature_c: float | None = None
    power_w: float | None = None
    process_vram: Mapping[int, int | None] | None = None


@dataclass(frozen=True)
class HardwareSample:
    """CPU, RAM and GPUs at one moment.

    Attributes:
        timestamp: Time of the sample, in seconds since the Unix epoch.
        cpu_percent: Use of all cores together, 0 to 100. None in the first sample of a
            reader, because the value is the mean since the sample before.
        ram_used_bytes: Memory that is not available to new programs (total minus available).
        ram_total_bytes: Installed memory that the system can use.
        cpu_temperature_c: CPU temperature. Only Linux gives it; None elsewhere.
        gpus: One entry per NVIDIA GPU. Empty when there is no GPU or no NVIDIA driver.
    """

    timestamp: float
    cpu_percent: float | None = None
    ram_used_bytes: int | None = None
    ram_total_bytes: int | None = None
    cpu_temperature_c: float | None = None
    gpus: tuple[GpuSample, ...] = field(default_factory=tuple)
