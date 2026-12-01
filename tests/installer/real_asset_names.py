"""Asset names of the llama.cpp release `b12800`, copied from
`gh api repos/ggml-org/llama.cpp/releases/tags/b12800 --jq '.assets[].name'` on 2026-11-26.
Not edited: the asset rules must work on what GitHub really has.
"""

REAL_TAG = "b12800"

REAL_ASSET_NAMES: tuple[str, ...] = (
    "cudart-llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz",
    "cudart-llama-b12800-bin-ubuntu-cuda-13.5-arm64.tar.gz",
    "cudart-llama-b12800-bin-ubuntu-cuda-13.5-x64.tar.gz",
    "cudart-llama-bin-win-cuda-12.4-x64.zip",
    "cudart-llama-bin-win-cuda-13.5-arm64.zip",
    "cudart-llama-bin-win-cuda-13.5-x64.zip",
    "llama-b12800-bin-android-arm64-snapdragon.tar.gz",
    "llama-b12800-bin-android-arm64.tar.gz",
    "llama-b12800-bin-linux-arm64-snapdragon.tar.gz",
    "llama-b12800-bin-macos-arm64.tar.gz",
    "llama-b12800-bin-macos-x64.tar.gz",
    "llama-b12800-bin-ubuntu-26.04-s390x.tar.gz",
    "llama-b12800-bin-ubuntu-arm64.tar.gz",
    "llama-b12800-bin-ubuntu-cuda-12.8-x64.tar.gz",
    "llama-b12800-bin-ubuntu-cuda-13.5-arm64.tar.gz",
    "llama-b12800-bin-ubuntu-cuda-13.5-x64.tar.gz",
    "llama-b12800-bin-ubuntu-openvino-2026.4.1-x64.tar.gz",
    "llama-b12800-bin-ubuntu-rocm-10.0-x64.tar.gz",
    "llama-b12800-bin-ubuntu-s390x.tar.gz",
    "llama-b12800-bin-ubuntu-sycl-fp16-x64.tar.gz",
    "llama-b12800-bin-ubuntu-sycl-fp32-x64.tar.gz",
    "llama-b12800-bin-ubuntu-vulkan-arm64.tar.gz",
    "llama-b12800-bin-ubuntu-vulkan-x64.tar.gz",
    "llama-b12800-bin-ubuntu-x64.tar.gz",
    "llama-b12800-bin-ubuntu-zdnn-s390x.tar.gz",
    "llama-b12800-bin-win-cpu-arm64.zip",
    "llama-b12800-bin-win-cpu-x64.zip",
    "llama-b12800-bin-win-cuda-12.4-x64.zip",
    "llama-b12800-bin-win-cuda-13.5-arm64.zip",
    "llama-b12800-bin-win-cuda-13.5-x64.zip",
    "llama-b12800-bin-win-opencl-adreno-arm64.zip",
    "llama-b12800-bin-win-openvino-2026.4.1-x64.zip",
    "llama-b12800-bin-win-rocm-10.0-x64.zip",
    "llama-b12800-bin-win-sycl-x64.zip",
    "llama-b12800-bin-win-vulkan-arm64.zip",
    "llama-b12800-bin-win-vulkan-x64.zip",
    "llama-b12800-ui.tar.gz",
    "llama-b12800-xcframework.zip",
)

# Header of `nvidia-smi` from a driver of 2026 (the real text of one machine).
_RULE = "+" + "-" * 89 + "+"
_COLUMNS = "+" + "-" * 41 + "+" + "-" * 24 + "+" + "-" * 22 + "+"
NVIDIA_SMI_NEW = "\n".join(
    [
        "Thu Nov 26 16:34:22 2026",
        _RULE,
        "| NVIDIA-SMI 610.88                 KMD Version: 610.88"
        "        CUDA UMD Version: 13.3     |",
        _COLUMNS,
        "",
    ]
)

# Header format of older drivers.
NVIDIA_SMI_OLD = "\n".join(
    [
        "",
        _RULE,
        "| NVIDIA-SMI 550.54.14              Driver Version: 550.54.14"
        "      CUDA Version: 12.4     |",
        _COLUMNS,
        "",
    ]
)
