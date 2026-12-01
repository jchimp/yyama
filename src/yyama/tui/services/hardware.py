"""Hardware statistics for the TUI (PRD 4.6, hardware part): the protocol and the real adapter.

The Dashboard screen (ROADMAP row 11) owns this module. Add a function here, in the protocol
and in the adapter, and in `tests/tui/fakes/hardware.py`.
"""

from typing import Protocol

from yyama.metrics.hardware import sample_hardware, shutdown_hardware
from yyama.metrics.types import HardwareSample


class HardwareService(Protocol):
    """CPU, RAM and NVIDIA GPU samples."""

    def sample(self) -> HardwareSample:
        """Read CPU, RAM and GPUs once. Call it from a worker, about once per second.

        A missing sensor gives None in the sample, never an error.
        """
        ...

    def shutdown(self) -> None:
        """Release NVML. The app calls it when it quits."""
        ...


class RealHardware:
    """`HardwareService` over `yyama.metrics.hardware`, with the readers of this process."""

    def sample(self) -> HardwareSample:
        """See `HardwareService.sample`."""
        return sample_hardware()

    def shutdown(self) -> None:
        """See `HardwareService.shutdown`."""
        shutdown_hardware()
