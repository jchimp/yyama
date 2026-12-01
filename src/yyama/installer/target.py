"""Find the system, the NVIDIA GPU and the backend to install (PRD 4.1)."""

import platform
import re
from dataclasses import dataclass

from yyama.core.errors import YyamaError
from yyama.core.process import CommandTimeoutError, SpawnFn, run_command, spawn_piped
from yyama.core.schemas import Backend
from yyama.installer.assets import AssetArch, AssetOs, CudaVersion, Target, parse_cuda_version

_OS_BY_SYSTEM: dict[str, AssetOs] = {"Windows": "win", "Linux": "ubuntu", "Darwin": "macos"}
_ARCH_BY_MACHINE: dict[str, AssetArch] = {
    "AMD64": "x64",
    "x86_64": "x64",
    "x64": "x64",
    "ARM64": "arm64",
    "arm64": "arm64",
    "aarch64": "arm64",
}

NVIDIA_SMI_TIMEOUT = 10.0
"""Seconds. A stuck driver can hang `nvidia-smi`."""


def detect_target(system: str | None = None, machine: str | None = None) -> Target:
    """Map the system and the CPU to the tokens of the asset names.

    Args:
        system: `platform.system()` text, for example `Windows`. None means this system.
        machine: `platform.machine()` text, for example `AMD64`. None means this CPU.

    Raises:
        YyamaError: llama.cpp publishes no build for the system, or yyama does not support it.
    """
    system_name = platform.system() if system is None else system
    machine_name = platform.machine() if machine is None else machine
    os = _OS_BY_SYSTEM.get(system_name)
    if os is None:
        raise YyamaError(f"Operating system '{system_name}' is not supported.")
    arch = _ARCH_BY_MACHINE.get(machine_name)
    if arch is None:
        raise YyamaError(f"CPU architecture '{machine_name}' is not supported.")
    return Target(os, arch)


@dataclass(frozen=True)
class NvidiaInfo:
    """What `nvidia-smi` says.

    Attributes:
        present: True when an NVIDIA GPU with a working driver is found.
        driver_cuda: The highest CUDA version that the driver supports, when it is known.
    """

    present: bool
    driver_cuda: CudaVersion | None = None


def parse_nvidia_smi_cuda(output: str) -> CudaVersion | None:
    """Find the CUDA version in the `nvidia-smi` header.

    Old drivers print `CUDA Version: 12.4`. New drivers print `CUDA UMD Version: 13.3`.

    Args:
        output: The standard output of `nvidia-smi`.
    """
    match = re.search(r"CUDA(?: UMD)? Version:\s*(\d+\.\d+)", output)
    return parse_cuda_version(match[1]) if match else None


def probe_nvidia(spawn: SpawnFn = spawn_piped) -> NvidiaInfo:
    """Look for an NVIDIA GPU with a working driver.

    Args:
        spawn: Starts the program. Tests give a fake.
    """
    try:
        result = run_command(["nvidia-smi"], timeout=NVIDIA_SMI_TIMEOUT, spawn=spawn)
    except OSError:
        # The program is absent on every system without an NVIDIA driver. That is an answer,
        # not a failure.
        return NvidiaInfo(present=False)
    except CommandTimeoutError:
        # A driver that hangs cannot run CUDA either.
        return NvidiaInfo(present=False)
    if result.code != 0:
        # `nvidia-smi` exists but cannot talk to a driver or a GPU, so CUDA would not work.
        return NvidiaInfo(present=False)
    return NvidiaInfo(present=True, driver_cuda=parse_nvidia_smi_cuda(result.stdout))


@dataclass(frozen=True)
class BackendChoice:
    """The backend that is chosen, and one sentence for the user that says why."""

    backend: Backend
    reason: str


def choose_backend(target: Target, nvidia: NvidiaInfo, available: list[Backend]) -> BackendChoice:
    """Pick the backend when the user gave none: cuda, then vulkan, then cpu; metal on macOS.

    Args:
        target: The system.
        nvidia: The result of `probe_nvidia`.
        available: The backends that the release has a build of for this system.
    """
    if target.os == "macos":
        return BackendChoice("metal", "macOS uses Metal.")
    if nvidia.present and "cuda" in available:
        return BackendChoice("cuda", "nvidia-smi found an NVIDIA GPU.")
    why = (
        "An NVIDIA GPU was found, but this release has no CUDA build for this system."
        if nvidia.present
        else "nvidia-smi found no NVIDIA GPU."
    )
    if "vulkan" in available:
        return BackendChoice("vulkan", f"{why} The release has a Vulkan build.")
    return BackendChoice("cpu", f"{why} The release has no Vulkan build for this system.")
