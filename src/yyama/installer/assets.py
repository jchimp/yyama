"""Read llama.cpp release asset names, and choose the assets to download.

Asset names change between releases. The rules here were checked against release `b12800`
(see `tests/installer/real_asset_names.py`). An asset that the rules do not know is ignored,
never guessed.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Protocol

from yyama.core.errors import YyamaError
from yyama.core.schemas import BACKENDS, Backend

type AssetOs = Literal["win", "ubuntu", "macos"]
"""Operating system token of the asset names."""

type AssetArch = Literal["x64", "arm64"]
"""CPU architecture token of the asset names."""


class Named(Protocol):
    """Anything with a file name: a release asset."""

    @property
    def name(self) -> str:
        """The asset file name."""
        ...


@dataclass(frozen=True)
class Target:
    """The system that an install is for, in the words of the asset names."""

    os: AssetOs
    arch: AssetArch


class CudaVersion(NamedTuple):
    """A CUDA toolkit version such as 12.4. Tuples compare as versions should."""

    major: int
    minor: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}"


@dataclass(frozen=True)
class ParsedAsset:
    """What one release asset name means.

    Attributes:
        kind: `main` has the llama.cpp programs. `cudart` has only the NVIDIA runtime
            libraries.
        os: Operating system token.
        arch: Architecture token.
        backend: The backend of the build.
        cuda: The CUDA version, for CUDA assets only.
    """

    kind: Literal["main", "cudart"]
    os: AssetOs
    arch: AssetArch
    backend: Backend
    cuda: CudaVersion | None = None


@dataclass(frozen=True)
class AssetSelection[T: Named]:
    """The assets to download for one system and backend.

    Attributes:
        main: The archive with the programs.
        runtime: NVIDIA runtime libraries that go in the same folder as the programs.
        cuda: The CUDA version of the chosen build.
        note: A warning for the user about the choice, when there is one.
    """

    main: T
    runtime: T | None = None
    cuda: CudaVersion | None = None
    note: str | None = None


# Real names (release b12800): `llama-b12800-bin-win-cuda-12.4-x64.zip`,
# `llama-b12800-bin-ubuntu-x64.tar.gz`, `llama-b12800-bin-macos-arm64.tar.gz`. The part between
# the OS and the architecture is the build variant. It is absent for the Ubuntu CPU build and
# for macOS.
_MAIN = re.compile(r"^llama-.+?-bin-(win|ubuntu|macos)-(?:(.+)-)?(x64|arm64)\.(?:zip|tar\.gz)$")

# Real names: `cudart-llama-bin-win-cuda-12.4-x64.zip` (no tag) and
# `cudart-llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz` (with tag).
_CUDART = re.compile(
    r"^cudart-llama-(?:.+-)?bin-(win|ubuntu)-cuda-(\d+)\.(\d+)-(x64|arm64)\.(?:zip|tar\.gz)$"
)

_CUDA_VARIANT = re.compile(r"^cuda-(\d+)\.(\d+)$")
_CUDA_VERSION = re.compile(r"^(\d+)\.(\d+)$")
_BINARY_ASSET = re.compile(r"^llama-.+-bin-")


def parse_cuda_version(text: str) -> CudaVersion | None:
    """Read a version such as `12.4`.

    Args:
        text: The text.

    Returns:
        The version, or None when the text is not `<major>.<minor>`.
    """
    match = _CUDA_VERSION.match(text.strip())
    return CudaVersion(int(match[1]), int(match[2])) if match else None


def _os(text: str) -> AssetOs:
    # The regexes only let these three through, so a mismatch is a programming error.
    if text == "win" or text == "ubuntu" or text == "macos":
        return text
    raise ValueError(text)


def _arch(text: str) -> AssetArch:
    if text == "x64" or text == "arm64":
        return text
    raise ValueError(text)


def parse_asset_name(name: str) -> ParsedAsset | None:
    """Read the OS, architecture and backend from a release asset name.

    Args:
        name: The asset file name.

    Returns:
        None for assets that yyama does not install: other backends (ROCm, SYCL, OpenVINO,
        OpenCL), other systems (Android, s390x) and files that are not binaries.
    """
    cudart = _CUDART.match(name)
    if cudart:
        return ParsedAsset(
            "cudart",
            _os(cudart[1]),
            _arch(cudart[4]),
            "cuda",
            CudaVersion(int(cudart[2]), int(cudart[3])),
        )
    main = _MAIN.match(name)
    if not main:
        return None
    os, variant, arch = _os(main[1]), main[2], _arch(main[3])
    if os == "macos":
        # The macOS build has no variant in its name. It is the Metal build.
        return ParsedAsset("main", os, arch, "metal") if variant is None else None
    # Windows names the CPU build `cpu`. Ubuntu gives it no variant.
    if (os == "win" and variant == "cpu") or (os == "ubuntu" and variant is None):
        return ParsedAsset("main", os, arch, "cpu")
    if variant == "vulkan":
        return ParsedAsset("main", os, arch, "vulkan")
    cuda = _CUDA_VARIANT.match(variant) if variant is not None else None
    if cuda:
        return ParsedAsset("main", os, arch, "cuda", CudaVersion(int(cuda[1]), int(cuda[2])))
    return None


def has_binary_assets(assets: Sequence[Named]) -> bool:
    """Return True when the release has a llama.cpp binary archive for any system."""
    return any(_BINARY_ASSET.match(asset.name) for asset in assets)


def _candidates[A: Named](assets: Sequence[A], target: Target) -> list[tuple[A, ParsedAsset]]:
    found: list[tuple[A, ParsedAsset]] = []
    for asset in assets:
        parsed = parse_asset_name(asset.name)
        if parsed and parsed.os == target.os and parsed.arch == target.arch:
            found.append((asset, parsed))
    return found


def available_backends(assets: Sequence[Named], target: Target) -> list[Backend]:
    """List the backends that the release has a build of for this system.

    Args:
        assets: The assets of the release.
        target: The system.

    Returns:
        The backends, in the order of `BACKENDS`.
    """
    found = {parsed.backend for _, parsed in _candidates(assets, target) if parsed.kind == "main"}
    return [backend for backend in BACKENDS if backend in found]


def select_assets[A: Named](
    assets: Sequence[A],
    target: Target,
    backend: Backend,
    driver_cuda: CudaVersion | None = None,
) -> AssetSelection[A]:
    """Choose the asset or assets to download for one system and backend.

    Args:
        assets: The assets of the release.
        target: The system.
        backend: The backend.
        driver_cuda: The highest CUDA version that the NVIDIA driver supports, when known.

    Returns:
        The archive with the programs and, for CUDA, the runtime archive.

    Raises:
        YyamaError: The release has no build for the system and backend. The hint names the
            backends that exist.
    """
    candidates = _candidates(assets, target)
    mains = [(a, p) for a, p in candidates if p.kind == "main" and p.backend == backend]
    if not mains:
        available = available_backends(assets, target)
        listing = ", ".join(available) if available else "none"
        raise YyamaError(
            f"This release has no prebuilt '{backend}' build for {target.os} {target.arch}.",
            f"Available backends for this system: {listing}.",
        )
    if backend != "cuda":
        return AssetSelection(main=mains[0][0])

    # A release has builds for more than one CUDA version (for example 12.4 and 13.5).
    versioned = sorted(
        ((a, p.cuda) for a, p in mains if p.cuda is not None), key=lambda item: item[1]
    )
    if not versioned:
        raise YyamaError("The CUDA assets of this release have no version in their names.")
    chosen_asset, chosen_cuda = versioned[0]
    lowest = chosen_cuda
    note: str | None = None
    if driver_cuda is None:
        # An older CUDA build runs on a newer driver, but not the reverse. Without the driver
        # version, the oldest build is the one most likely to run.
        if len(versioned) > 1:
            note = (
                f"The NVIDIA driver version is not known. Chose the oldest CUDA build ({lowest})."
            )
    else:
        usable = [item for item in versioned if item[1] <= driver_cuda]
        if usable:
            chosen_asset, chosen_cuda = usable[-1]
        else:
            note = (
                f"The NVIDIA driver supports CUDA {driver_cuda}, which is older than every CUDA "
                f"build of this release. Chose {lowest}; it can fail to start. Update the "
                "driver or use '--backend vulkan'."
            )

    runtime = next((a for a, p in candidates if p.kind == "cudart" and p.cuda == chosen_cuda), None)
    if runtime is None:
        # The build can still run when the CUDA toolkit is installed on the system.
        missing = "This release has no CUDA runtime library asset for the chosen build."
        note = missing if note is None else f"{note} {missing}"
    return AssetSelection(main=chosen_asset, runtime=runtime, cuda=chosen_cuda, note=note)
