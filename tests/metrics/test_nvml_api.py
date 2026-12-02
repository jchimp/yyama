from types import SimpleNamespace

import pytest

from yyama.metrics import nvml_api
from yyama.metrics.nvidia import NvmlError
from yyama.metrics.nvml_api import PynvmlApi

MIB = 1024 * 1024


class FakeNvmlError(Exception):
    """Stands for `pynvml.NVMLError`."""


def fake_pynvml(*, with_v2: bool, v2_fails: bool = False) -> SimpleNamespace:
    """A `pynvml` whose v1 struct counts the reserved memory as used, like the real driver."""

    def get_info(handle: object, version: object = None) -> SimpleNamespace:
        del handle
        if version is None:
            return SimpleNamespace(used=2484 * MIB, free=22092 * MIB, total=24576 * MIB)
        if v2_fails:
            raise FakeNvmlError("Function Not Found")
        return SimpleNamespace(
            used=2230 * MIB, reserved=254 * MIB, free=22092 * MIB, total=24576 * MIB
        )

    module = SimpleNamespace(
        NVMLError=FakeNvmlError,
        nvmlDeviceGetHandleByIndex=lambda index: index,
        nvmlDeviceGetMemoryInfo=get_info,
    )
    if with_v2:
        module.nvmlMemory_v2 = object()
    return module


def test_used_memory_leaves_out_the_reserved_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nvml_api, "pynvml", fake_pynvml(with_v2=True))
    # 2230 MiB is what nvidia-smi shows as memory.used. The v1 value is 2484 MiB.
    assert PynvmlApi().memory_bytes(0) == (2230 * MIB, 24576 * MIB)


@pytest.mark.parametrize(("with_v2", "v2_fails"), [(False, False), (True, True)])
def test_falls_back_to_v1_without_v2(
    monkeypatch: pytest.MonkeyPatch, with_v2: bool, v2_fails: bool
) -> None:
    monkeypatch.setattr(nvml_api, "pynvml", fake_pynvml(with_v2=with_v2, v2_fails=v2_fails))
    assert PynvmlApi().memory_bytes(0) == (2484 * MIB, 24576 * MIB)


def test_a_failed_v1_after_a_failed_v2_is_an_nvml_error(monkeypatch: pytest.MonkeyPatch) -> None:
    module = fake_pynvml(with_v2=True, v2_fails=True)

    def fail(handle: object, version: object = None) -> SimpleNamespace:
        raise FakeNvmlError("Unknown Error")

    module.nvmlDeviceGetMemoryInfo = fail
    monkeypatch.setattr(nvml_api, "pynvml", module)
    with pytest.raises(NvmlError):
        PynvmlApi().memory_bytes(0)
