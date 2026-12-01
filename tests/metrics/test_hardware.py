from yyama.metrics.hardware import HardwareReaders, sample_hardware
from yyama.metrics.nvidia import NvidiaReader
from yyama.metrics.system import CpuUseMeter

from .fakes import FakeNvml, FakeSystem


def make_readers(nvml: FakeNvml) -> HardwareReaders:
    system = FakeSystem()
    return HardwareReaders(system, CpuUseMeter(system), NvidiaReader(nvml))


def test_sample_joins_system_and_gpu_data() -> None:
    sample = sample_hardware(make_readers(FakeNvml()))
    assert sample.ram_used_bytes == 1
    assert sample.ram_total_bytes == 2
    assert sample.cpu_temperature_c is None
    assert len(sample.gpus) == 1
    assert sample.timestamp > 0


def test_first_sample_has_no_cpu_percent_and_the_second_has() -> None:
    readers = make_readers(FakeNvml())
    assert sample_hardware(readers).cpu_percent is None
    assert sample_hardware(readers).cpu_percent == 37.5


def test_machine_without_nvidia_gives_a_sample_with_no_gpus() -> None:
    sample = sample_hardware(make_readers(FakeNvml(init_error=True)))
    assert sample.gpus == ()
    assert sample.ram_total_bytes == 2
