"""Suggest a context size and a GPU layer setting for a model (PRD 4.4 "Suggestions").

The function only returns data. It reads no hardware: the caller passes the free VRAM. Nothing
applies a suggestion without the user.
"""

from dataclasses import dataclass

from yyama.core.schemas import GpuLayers, ModelFile

GIB = 1024**3

MIN_HEADROOM_BYTES = GIB
HEADROOM_FRACTION = 0.20
"""The GPU needs room for more than the weights: the KV cache and the compute buffers. The
headroom is the larger of `MIN_HEADROOM_BYTES` and this fraction of the file size."""

CONTEXT_CAP_ON_GPU = 32768
CONTEXT_CAP_PARTIAL = 8192
"""Most tokens that is suggested. The KV cache grows with the context and its size per token
is not in the metadata that yyama stores, so the cap stays low and the user raises it."""


@dataclass(frozen=True)
class Suggestion:
    """A suggested setting and the reason for it, in one line.

    Attributes:
        ctx_size: Tokens, or None when there is nothing to suggest (leave the field empty).
        ctx_reason: One line.
        gpu_layers: A layer setting, or None when there is nothing to suggest.
        gpu_reason: One line.
    """

    ctx_size: int | None
    ctx_reason: str
    gpu_layers: GpuLayers | None
    gpu_reason: str


def _headroom(size_bytes: int) -> int:
    return max(MIN_HEADROOM_BYTES, int(size_bytes * HEADROOM_FRACTION))


def _gib(value: int) -> str:
    return f"{value / GIB:.1f} GiB"


def suggest_settings(model: ModelFile, free_vram_bytes: int | None) -> Suggestion:
    """Suggest `ctx_size` and `gpu_layers` for a model.

    The rule is conservative and approximate. It does not know the KV cache size, so it keeps
    headroom and caps the context.

    GPU layers, with `headroom = max(1 GiB, 20% of size_bytes)`:

    - No GPU (`free_vram_bytes` is None): `0`.
    - `size_bytes + headroom <= free VRAM`: `all`.
    - Else, when `block_count` is known: `floor((free - headroom) / (size_bytes /
      block_count))` layers, at least 0 and at most `block_count - 1`.
    - Else (the layer count is not stored): `auto`, so that `llama-server` fits the layers.

    Context size, from the trained context `T` (`context_length`):

    - `T` is unknown: no suggestion.
    - The whole model is on the GPU: `min(T, 32768)`.
    - Otherwise (partly on the GPU, or on the CPU): `min(T, 8192)`.

    Args:
        model: The record of the model file (`size_bytes`, `context_length`, `block_count`).
        free_vram_bytes: Free VRAM in bytes, or None when there is no GPU. The caller reads
            it.

    Returns:
        The suggestion. The caller shows it and applies it only when the user agrees.
    """
    size = model.size_bytes
    headroom = _headroom(size)
    gpu_layers: GpuLayers
    all_on_gpu = False

    if free_vram_bytes is None:
        gpu_layers = 0
        gpu_reason = "No GPU was found, so no layer goes to a GPU."
    elif size + headroom <= free_vram_bytes:
        gpu_layers = "all"
        all_on_gpu = True
        gpu_reason = (
            f"The model ({_gib(size)}) fits in the free VRAM ({_gib(free_vram_bytes)}) "
            f"with {_gib(headroom)} of headroom."
        )
    elif model.block_count:
        per_layer = size / model.block_count
        layers = int((free_vram_bytes - headroom) // per_layer)
        gpu_layers = max(0, min(layers, model.block_count - 1))
        gpu_reason = (
            f"The model ({_gib(size)}) does not fit in the free VRAM ({_gib(free_vram_bytes)}) "
            f"with {_gib(headroom)} of headroom: {gpu_layers} of {model.block_count} layers."
        )
    else:
        gpu_layers = "auto"
        gpu_reason = (
            f"The model ({_gib(size)}) does not fit in the free VRAM ({_gib(free_vram_bytes)}) "
            "and its layer count is unknown: let llama-server fit the layers."
        )

    trained = model.context_length
    ctx_size: int | None
    if trained is None:
        ctx_size = None
        ctx_reason = "The file does not state its context length: use the llama-server default."
    else:
        cap = CONTEXT_CAP_ON_GPU if all_on_gpu else CONTEXT_CAP_PARTIAL
        ctx_size = min(trained, cap)
        if ctx_size == trained:
            ctx_reason = f"The model was trained for {trained} tokens."
        else:
            ctx_reason = (
                f"Capped at {cap} tokens (trained for {trained}) to keep the KV cache small."
            )
    return Suggestion(ctx_size, ctx_reason, gpu_layers, gpu_reason)
