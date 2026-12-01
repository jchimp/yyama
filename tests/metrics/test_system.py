from collections.abc import Sequence

from yyama.metrics.system import (
    CpuUseMeter,
    PsutilApi,
    TemperatureReading,
    pick_cpu_temperature,
    read_process_rss,
)

from .fakes import FakeSystem


def test_first_cpu_reading_is_none_then_a_value() -> None:
    meter = CpuUseMeter(FakeSystem())
    assert meter.read() is None
    assert meter.read() == 37.5


def test_cpu_reading_is_clamped_to_0_100() -> None:
    meter = CpuUseMeter(FakeSystem(cpu_values=[0.0, 140.0, -3.0]))
    meter.read()
    assert meter.read() == 100.0
    assert meter.read() == 0.0


def test_temperature_prefers_the_package_sensor() -> None:
    readings = [
        TemperatureReading("nvme", "Composite", 40.0),
        TemperatureReading("coretemp", "Core 0", 50.0),
        TemperatureReading("coretemp", "Package id 0", 55.0),
    ]
    assert pick_cpu_temperature(readings) == 55.0


def test_temperature_falls_back_to_the_first_cpu_sensor() -> None:
    readings = [TemperatureReading("coretemp", "Core 0", 50.0)]
    assert pick_cpu_temperature(readings) == 50.0


def test_temperature_is_none_without_a_cpu_sensor_or_with_a_broken_one() -> None:
    assert pick_cpu_temperature([]) is None
    assert pick_cpu_temperature([TemperatureReading("nvme", "", 40.0)]) is None
    assert pick_cpu_temperature([TemperatureReading("k10temp", "Tctl", 255.0)]) is None


def test_process_rss_leaves_out_a_process_that_cannot_be_read() -> None:
    api = FakeSystem(rss={10: 4096})
    assert read_process_rss(api, [10, 11]) == {10: 4096}


def test_real_psutil_adapter_gives_plausible_values() -> None:
    api = PsutilApi()
    memory = api.memory()
    assert 0 < memory.used <= memory.total
    assert api.process_rss(2**22 + 1) is None  # a pid that does not exist
    assert isinstance(api.temperatures(), Sequence)
