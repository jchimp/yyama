from dataclasses import dataclass

import pytest

from tests.installer.real_asset_names import REAL_ASSET_NAMES
from yyama.core.errors import YyamaError
from yyama.core.schemas import Backend
from yyama.installer.assets import (
    AssetArch,
    AssetOs,
    CudaVersion,
    ParsedAsset,
    Target,
    available_backends,
    has_binary_assets,
    parse_asset_name,
    select_assets,
)


@dataclass(frozen=True)
class Asset:
    name: str


ASSETS = [Asset(name) for name in REAL_ASSET_NAMES]


@dataclass(frozen=True)
class Case:
    os: AssetOs
    arch: AssetArch
    backend: Backend
    main: str
    runtime: str | None = None
    driver: CudaVersion | None = None


CASES = [
    Case("win", "x64", "cpu", "llama-b12800-bin-win-cpu-x64.zip"),
    Case("win", "arm64", "cpu", "llama-b12800-bin-win-cpu-arm64.zip"),
    Case("win", "x64", "vulkan", "llama-b12800-bin-win-vulkan-x64.zip"),
    Case("win", "arm64", "vulkan", "llama-b12800-bin-win-vulkan-arm64.zip"),
    Case(
        "win",
        "x64",
        "cuda",
        "llama-b12800-bin-win-cuda-13.5-x64.zip",
        "cudart-llama-bin-win-cuda-13.5-x64.zip",
        CudaVersion(13, 5),
    ),
    # The driver supports 13.3, and the 13.5 build is newer than that, so 12.4 is the choice.
    Case(
        "win",
        "x64",
        "cuda",
        "llama-b12800-bin-win-cuda-12.4-x64.zip",
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
        CudaVersion(13, 3),
    ),
    Case(
        "win",
        "arm64",
        "cuda",
        "llama-b12800-bin-win-cuda-13.5-arm64.zip",
        "cudart-llama-bin-win-cuda-13.5-arm64.zip",
        CudaVersion(14, 0),
    ),
    Case("ubuntu", "x64", "cpu", "llama-b12800-bin-ubuntu-x64.tar.gz"),
    Case("ubuntu", "arm64", "cpu", "llama-b12800-bin-ubuntu-arm64.tar.gz"),
    Case("ubuntu", "x64", "vulkan", "llama-b12800-bin-ubuntu-vulkan-x64.tar.gz"),
    Case("ubuntu", "arm64", "vulkan", "llama-b12800-bin-ubuntu-vulkan-arm64.tar.gz"),
    Case(
        "ubuntu",
        "x64",
        "cuda",
        "llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz",
        "cudart-llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz",
        CudaVersion(12, 9),
    ),
    Case(
        "ubuntu",
        "x64",
        "cuda",
        "llama-b12800-bin-ubuntu-cuda-13.5-x64.tar.gz",
        "cudart-llama-b12800-bin-ubuntu-cuda-13.5-x64.tar.gz",
        CudaVersion(13, 6),
    ),
    Case(
        "ubuntu",
        "arm64",
        "cuda",
        "llama-b12800-bin-ubuntu-cuda-13.5-arm64.tar.gz",
        "cudart-llama-b12800-bin-ubuntu-cuda-13.5-arm64.tar.gz",
        CudaVersion(13, 5),
    ),
    Case("macos", "arm64", "metal", "llama-b12800-bin-macos-arm64.tar.gz"),
    Case("macos", "x64", "metal", "llama-b12800-bin-macos-x64.tar.gz"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c.os}-{c.arch}-{c.backend}-{c.main}")
def test_select_assets_with_the_real_names(case: Case) -> None:
    selection = select_assets(ASSETS, Target(case.os, case.arch), case.backend, case.driver)
    assert selection.main.name == case.main
    assert (selection.runtime.name if selection.runtime else None) == case.runtime
    assert selection.note is None


def test_chooses_the_oldest_cuda_build_when_the_driver_is_not_known() -> None:
    selection = select_assets(ASSETS, Target("win", "x64"), "cuda")
    assert selection.main.name == "llama-b12800-bin-win-cuda-12.4-x64.zip"
    assert selection.runtime is not None
    assert selection.runtime.name == "cudart-llama-bin-win-cuda-12.4-x64.zip"
    assert selection.note is not None
    assert "not known" in selection.note


def test_warns_when_the_driver_is_older_than_every_cuda_build() -> None:
    selection = select_assets(ASSETS, Target("ubuntu", "x64"), "cuda", CudaVersion(11, 8))
    assert selection.main.name == "llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz"
    assert selection.note is not None
    assert "older than every CUDA build" in selection.note


def test_installs_cuda_without_the_runtime_when_the_release_has_none_and_warns() -> None:
    without_runtime = [asset for asset in ASSETS if not asset.name.startswith("cudart-")]
    selection = select_assets(without_runtime, Target("win", "x64"), "cuda", CudaVersion(13, 5))
    assert selection.main.name == "llama-b12800-bin-win-cuda-13.5-x64.zip"
    assert selection.runtime is None
    assert selection.note is not None
    assert "no CUDA runtime library asset" in selection.note


def test_names_the_available_backends_when_the_backend_has_no_build() -> None:
    with pytest.raises(YyamaError) as caught:
        select_assets(ASSETS, Target("macos", "arm64"), "cuda")
    assert "no prebuilt 'cuda' build for macos arm64" in caught.value.message
    assert caught.value.hint == "Available backends for this system: metal."
    with pytest.raises(YyamaError) as caught:
        select_assets(ASSETS, Target("ubuntu", "x64"), "metal")
    assert caught.value.hint == "Available backends for this system: cpu, cuda, vulkan."


def test_a_release_with_no_linux_cuda_build_gives_a_clear_error() -> None:
    no_linux_cuda = [a for a in ASSETS if "ubuntu-cuda" not in a.name]
    with pytest.raises(YyamaError) as caught:
        select_assets(no_linux_cuda, Target("ubuntu", "x64"), "cuda")
    assert caught.value.hint == "Available backends for this system: cpu, vulkan."


def test_lists_the_available_backends_per_system() -> None:
    assert available_backends(ASSETS, Target("win", "x64")) == ["cpu", "cuda", "vulkan"]
    assert available_backends(ASSETS, Target("macos", "x64")) == ["metal"]
    assert available_backends([], Target("win", "x64")) == []


@pytest.mark.parametrize(
    "name",
    [
        "llama-b12800-bin-android-arm64.tar.gz",
        "llama-b12800-bin-linux-arm64-snapdragon.tar.gz",
        "llama-b12800-bin-ubuntu-26.04-s390x.tar.gz",
        "llama-b12800-bin-ubuntu-rocm-10.0-x64.tar.gz",
        "llama-b12800-bin-ubuntu-sycl-fp16-x64.tar.gz",
        "llama-b12800-bin-win-opencl-adreno-arm64.zip",
        "llama-b12800-bin-win-openvino-2026.4.1-x64.zip",
        "llama-b12800-ui.tar.gz",
        "llama-b12800-xcframework.zip",
        "nightly-tag.txt",
    ],
)
def test_ignores_builds_that_yyama_does_not_install(name: str) -> None:
    assert parse_asset_name(name) is None


def test_reads_both_forms_of_the_cuda_runtime_name() -> None:
    assert parse_asset_name("cudart-llama-bin-win-cuda-12.4-x64.zip") == ParsedAsset(
        "cudart", "win", "x64", "cuda", CudaVersion(12, 4)
    )
    assert parse_asset_name("cudart-llama-b12800-bin-ubuntu-cuda-13.5-arm64.tar.gz") == (
        ParsedAsset("cudart", "ubuntu", "arm64", "cuda", CudaVersion(13, 5))
    )


def test_classifies_the_real_names_as_expected_in_total() -> None:
    parsed = [name for name in REAL_ASSET_NAMES if parse_asset_name(name) is not None]
    # 6 runtime archives + 2 macOS + 7 Ubuntu + 7 Windows builds.
    assert len(parsed) == 22


def test_has_binary_assets_is_true_for_a_build_release_and_false_for_a_stable_release() -> None:
    assert has_binary_assets(ASSETS)
    assert not has_binary_assets([Asset("nightly-tag.txt")])
