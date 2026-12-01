"""Tests of alias derivation and uniqueness."""

import pytest

from yyama.core.schemas import is_valid_name
from yyama.files.aliases import MAX_ALIAS_LENGTH, derive_alias, unique_alias


@pytest.mark.parametrize(
    ("file", "alias"),
    [
        ("SmolLM2-135M-Instruct-Q4_K_M.gguf", "smollm2-135m-instruct-q4_k_m"),
        ("user/repo/Model.GGUF", "model"),
        (r"user\repo\Model.gguf", "model"),
        ("Big-Model-00001-of-00003.gguf", "big-model"),
        ("my model (v2) final.gguf", "my-model-v2-final"),
        ("---odd.gguf", "odd"),
        ("trailing-._.gguf", "trailing"),
        ("日本語.gguf", "model"),
        (".gguf", "model"),
    ],
)
def test_derive_alias(file: str, alias: str) -> None:
    assert derive_alias(file) == alias
    assert is_valid_name(alias)


def test_derive_alias_keeps_the_length_limit() -> None:
    alias = derive_alias("a" * 100 + ".gguf")

    assert len(alias) == MAX_ALIAS_LENGTH
    assert is_valid_name(alias)


def test_unique_alias_returns_the_base_when_free() -> None:
    assert unique_alias("model", ["other"]) == "model"


def test_unique_alias_adds_a_counter_and_ignores_case() -> None:
    assert unique_alias("model", ["Model"]) == "model-2"
    assert unique_alias("model", ["model", "MODEL-2"]) == "model-3"


def test_unique_alias_keeps_the_length_limit() -> None:
    base = "a" * MAX_ALIAS_LENGTH

    result = unique_alias(base, [base])

    assert len(result) == MAX_ALIAS_LENGTH
    assert result.endswith("-2")
