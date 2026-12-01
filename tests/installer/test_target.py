import pytest

from tests.installer.real_asset_names import NVIDIA_SMI_NEW, NVIDIA_SMI_OLD
from tests.support import FakeChild, FakeSpawn
from yyama.core.errors import YyamaError
from yyama.installer.assets import CudaVersion, Target
from yyama.installer.target import (
    NvidiaInfo,
    choose_backend,
    detect_target,
    parse_nvidia_smi_cuda,
    probe_nvidia,
)


def test_detect_target_maps_the_system_names_to_asset_tokens() -> None:
    assert detect_target("Windows", "AMD64") == Target("win", "x64")
    assert detect_target("Linux", "aarch64") == Target("ubuntu", "arm64")
    assert detect_target("Linux", "x86_64") == Target("ubuntu", "x64")
    assert detect_target("Darwin", "arm64") == Target("macos", "arm64")


def test_detect_target_rejects_systems_with_no_build() -> None:
    with pytest.raises(YyamaError, match="'FreeBSD' is not supported"):
        detect_target("FreeBSD", "x86_64")
    with pytest.raises(YyamaError, match="'s390x' is not supported"):
        detect_target("Linux", "s390x")


def test_reads_the_old_and_the_new_nvidia_smi_header() -> None:
    assert parse_nvidia_smi_cuda(NVIDIA_SMI_OLD) == CudaVersion(12, 4)
    assert parse_nvidia_smi_cuda(NVIDIA_SMI_NEW) == CudaVersion(13, 3)
    assert parse_nvidia_smi_cuda("no header") is None


def test_probe_reports_no_gpu_when_nvidia_smi_is_not_installed() -> None:
    spawn = FakeSpawn(error=FileNotFoundError())
    assert probe_nvidia(spawn) == NvidiaInfo(present=False)


def test_probe_reports_no_gpu_when_nvidia_smi_fails() -> None:
    spawn = FakeSpawn(child=FakeChild(code=9, stderr="NVIDIA-SMI has failed"))
    assert probe_nvidia(spawn) == NvidiaInfo(present=False)


def test_probe_reports_no_gpu_when_nvidia_smi_hangs() -> None:
    child = FakeChild(hang=True)
    assert probe_nvidia(FakeSpawn(child=child)) == NvidiaInfo(present=False)
    assert child.killed


def test_probe_reports_the_gpu_and_the_driver_cuda_version() -> None:
    spawn = FakeSpawn(child=FakeChild(stdout=NVIDIA_SMI_NEW))
    assert probe_nvidia(spawn) == NvidiaInfo(present=True, driver_cuda=CudaVersion(13, 3))
    assert spawn.calls == [["nvidia-smi"]]


class TestChooseBackend:
    def test_metal_on_macos(self) -> None:
        choice = choose_backend(Target("macos", "arm64"), NvidiaInfo(False), ["metal"])
        assert choice.backend == "metal"

    def test_cuda_when_an_nvidia_gpu_is_found(self) -> None:
        win = Target("win", "x64")
        assert choose_backend(win, NvidiaInfo(True), ["cpu", "cuda", "vulkan"]).backend == "cuda"

    def test_vulkan_with_no_nvidia_gpu_when_the_release_has_a_vulkan_build(self) -> None:
        linux = Target("ubuntu", "x64")
        choice = choose_backend(linux, NvidiaInfo(False), ["cpu", "cuda", "vulkan"])
        assert choice.backend == "vulkan"

    def test_cpu_when_the_release_has_no_vulkan_build(self) -> None:
        assert choose_backend(Target("ubuntu", "x64"), NvidiaInfo(False), ["cpu"]).backend == "cpu"

    def test_not_cuda_when_the_release_has_no_cuda_build_for_the_system(self) -> None:
        choice = choose_backend(Target("ubuntu", "x64"), NvidiaInfo(True), ["cpu", "vulkan"])
        assert choice.backend == "vulkan"
        assert "no CUDA build" in choice.reason
