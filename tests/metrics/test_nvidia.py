from yyama.metrics.nvidia import NvidiaReader, merge_processes

from .fakes import FakeNvml


def test_a_full_sample() -> None:
    reader = NvidiaReader(FakeNvml(compute={7: 500}))
    (gpu,) = reader.sample()
    assert gpu.index == 0
    assert gpu.name == "GPU 0"
    assert gpu.load_percent == 12.0
    assert (gpu.vram_used_bytes, gpu.vram_total_bytes) == (100, 1000)
    assert gpu.temperature_c == 61.0
    assert gpu.power_w == 150.5
    assert gpu.process_vram == {7: 500}


def test_no_driver_gives_an_empty_list_and_is_not_asked_again() -> None:
    api = FakeNvml(init_error=True)
    reader = NvidiaReader(api)
    assert reader.sample() == ()
    assert reader.sample() == ()
    assert api.calls == ["init"]


def test_no_gpu_gives_an_empty_list() -> None:
    assert NvidiaReader(FakeNvml(count=0)).sample() == ()


def test_init_happens_once_and_lazily() -> None:
    api = FakeNvml()
    reader = NvidiaReader(api)
    assert api.calls == []
    reader.sample()
    reader.sample()
    assert api.calls.count("init") == 1


def test_one_failed_query_gives_none_for_that_value_only() -> None:
    reader = NvidiaReader(FakeNvml(failing=frozenset({"temperature", "power", "memory"})))
    (gpu,) = reader.sample()
    assert gpu.temperature_c is None
    assert gpu.power_w is None
    assert gpu.vram_used_bytes is None
    assert gpu.vram_total_bytes is None
    assert gpu.load_percent == 12.0
    assert gpu.name == "GPU 0"


def test_both_process_queries_failing_gives_none_not_an_empty_mapping() -> None:
    reader = NvidiaReader(FakeNvml(failing=frozenset({"compute", "graphics"})))
    assert reader.sample()[0].process_vram is None


def test_one_process_query_failing_keeps_the_other() -> None:
    reader = NvidiaReader(FakeNvml(failing=frozenset({"compute"}), graphics={3: 10}))
    assert reader.sample()[0].process_vram == {3: 10}


def test_windows_style_processes_have_a_pid_and_no_size() -> None:
    reader = NvidiaReader(FakeNvml(compute={1: None}, graphics={1: None, 2: None}))
    assert reader.sample()[0].process_vram == {1: None, 2: None}


def test_merge_takes_the_larger_known_value() -> None:
    assert merge_processes({1: 10, 2: None}, {1: 30, 2: 5, 3: None}) == {1: 30, 2: 5, 3: None}
    assert merge_processes(None, None) is None
    assert merge_processes({}, None) == {}


def test_name_is_asked_once_per_gpu() -> None:
    api = FakeNvml()
    reader = NvidiaReader(api)
    reader.sample()
    reader.sample()
    assert api.calls.count("name") == 1


def test_close_shuts_nvml_down_and_a_later_sample_starts_it_again() -> None:
    api = FakeNvml()
    reader = NvidiaReader(api)
    reader.sample()
    reader.close()
    assert api.calls.count("shutdown") == 1
    reader.sample()
    assert api.calls.count("init") == 2


def test_close_before_any_sample_does_nothing() -> None:
    api = FakeNvml()
    NvidiaReader(api).close()
    assert api.calls == []


def test_a_failing_shutdown_is_not_an_error() -> None:
    api = FakeNvml(failing=frozenset({"shutdown"}))
    reader = NvidiaReader(api)
    reader.sample()
    reader.close()
