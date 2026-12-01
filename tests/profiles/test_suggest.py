from tests.profiles.support import NOW
from yyama.core.schemas import ModelFile
from yyama.profiles.suggest import GIB, suggest_settings


def model(size_gib: float, context: int | None = 4096, layers: int | None = 32) -> ModelFile:
    return ModelFile.model_validate(
        {
            "alias": "m",
            "file": "m.gguf",
            "size_bytes": int(size_gib * GIB),
            "added_at": NOW,
            "context_length": context,
            "block_count": layers,
        }
    )


def test_no_gpu_gives_zero_layers_and_a_capped_context() -> None:
    result = suggest_settings(model(4, context=131072), None)
    assert result.gpu_layers == 0
    assert result.ctx_size == 8192
    assert "No GPU" in result.gpu_reason
    assert "Capped at 8192" in result.ctx_reason


def test_whole_model_with_headroom_gives_all() -> None:
    # 4 GiB + max(1 GiB, 0.8 GiB) = 5 GiB needed.
    result = suggest_settings(model(4, context=131072), 6 * GIB)
    assert result.gpu_layers == "all"
    assert result.ctx_size == 32768


def test_exact_headroom_boundary_fits() -> None:
    assert suggest_settings(model(4), 5 * GIB).gpu_layers == "all"
    assert suggest_settings(model(4), 5 * GIB - 1).gpu_layers != "all"


def test_headroom_is_a_fifth_of_a_large_file() -> None:
    # 20 GiB + 4 GiB = 24 GiB needed.
    assert suggest_settings(model(20), 24 * GIB).gpu_layers == "all"
    assert suggest_settings(model(20), 23 * GIB).gpu_layers != "all"


def test_partial_offload_is_proportional_and_leaves_headroom() -> None:
    # 20 GiB over 40 layers = 0.5 GiB a layer. (12 - 4) / 0.5 = 16 layers.
    result = suggest_settings(model(20, layers=40), 12 * GIB)
    assert result.gpu_layers == 16
    assert result.ctx_size == 4096
    assert "16 of 40" in result.gpu_reason


def test_partial_offload_never_reaches_all_layers() -> None:
    # Almost fits: 23.9 GiB free for 20 GiB (needs 24). The result stays below the layer count.
    result = suggest_settings(model(20, layers=40), int(23.9 * GIB))
    assert result.gpu_layers == 39


def test_almost_no_vram_gives_zero_layers() -> None:
    assert suggest_settings(model(20, layers=40), GIB // 2).gpu_layers == 0


def test_unknown_layer_count_gives_auto() -> None:
    assert suggest_settings(model(20, layers=None), 12 * GIB).gpu_layers == "auto"
    assert suggest_settings(model(20, layers=0), 12 * GIB).gpu_layers == "auto"


def test_context_is_the_trained_context_when_it_is_small() -> None:
    result = suggest_settings(model(1, context=2048), 24 * GIB)
    assert result.ctx_size == 2048
    assert "trained for 2048" in result.ctx_reason


def test_unknown_context_gives_no_suggestion() -> None:
    result = suggest_settings(model(1, context=None), 24 * GIB)
    assert result.ctx_size is None
    assert "llama-server default" in result.ctx_reason
