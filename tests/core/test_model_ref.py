import pytest

from yyama.core.errors import YyamaError
from yyama.core.model_ref import ModelRef, is_model_ref, parse_model_ref


def test_parses_a_repo_with_a_quantization() -> None:
    assert parse_model_ref("user/repo-GGUF:Q4_K_M") == ModelRef("user/repo-GGUF", "Q4_K_M")


def test_parses_a_repo_without_a_quantization() -> None:
    assert parse_model_ref("user/repo") == ModelRef("user/repo")


@pytest.mark.parametrize("text", ["tiny", "user/repo:", "a/b/c", "user/repo:Q4:x", "", "a b/c"])
def test_refuses_text_that_is_not_a_reference(text: str) -> None:
    assert not is_model_ref(text)
    with pytest.raises(YyamaError, match="not a model reference"):
        parse_model_ref(text)


def test_formats_back_to_the_same_text() -> None:
    assert str(parse_model_ref("user/repo:Q8_0")) == "user/repo:Q8_0"
    assert str(ModelRef("user/repo")) == "user/repo"
