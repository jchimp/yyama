import pytest

from yyama.core.model_files import is_projector_file


@pytest.mark.parametrize(
    "file",
    [
        "mmproj-F16.gguf",
        "mmproj-model-Q8_0.gguf",
        "gemma-3-4b.mmproj.F16.gguf",
        "MMPROJ_BF16.gguf",
        "user/repo/mmproj-F32.gguf",
        r"user\repo\mmproj-F32.gguf",
    ],
)
def test_finds_projector_files(file: str) -> None:
    assert is_projector_file(file)


@pytest.mark.parametrize(
    "file", ["model-Q4_K_M.gguf", "mmprojector.gguf", "mmproj/model.gguf", "xmmproj-F16.gguf"]
)
def test_refuses_other_files(file: str) -> None:
    assert not is_projector_file(file)
