"""Tests of the file choice: quantization labels, split models and projectors.

The trees are real answers of the Hugging Face API (`data/real_responses.json`).
"""

import pytest

from tests.hf.fake_hub import real_tree
from yyama.core.errors import YyamaError
from yyama.hf.files import (
    RepoEntry,
    choose_model,
    choose_projector,
    group_repo_files,
    parse_quant,
)
from yyama.hf.model import RepoFile

SMOLLM2 = "SMOLLM2_BARTOWSKI"
GEMMA3 = "GEMMA3_UNSLOTH"
LLAMA70B = "LLAMA31_70B_BARTOWSKI"
TINYGEMMA3 = "TINYGEMMA3"
STORIES = "STORIES_SPLIT"
TINYLLAMA = "TINYLLAMA_THEBLOKE"
MRADERMACHER = "SMOLLM2_MRADERMACHER"


def _entries(name: str) -> tuple[str, list[RepoEntry]]:
    repo, files = real_tree(name)
    return repo, group_repo_files(files)


def _files(*specs: tuple[str, int]) -> list[RepoFile]:
    return [RepoFile(path, size) for path, size in specs]


@pytest.mark.parametrize(
    ("name", "quant"),
    [
        ("SmolLM2-135M-Instruct-Q4_K_M.gguf", "Q4_K_M"),
        ("SmolLM2-135M-Instruct-Q4_K_L.gguf", "Q4_K_L"),
        ("SmolLM2-135M-Instruct-Q4_0_4_4.gguf", "Q4_0_4_4"),
        ("SmolLM2-135M-Instruct-IQ4_XS.gguf", "IQ4_XS"),
        ("SmolLM2-135M-Instruct-f16.gguf", "f16"),
        ("gemma-3-4b-it-BF16.gguf", "BF16"),
        ("gemma-3-4b-it-UD-Q4_K_XL.gguf", "UD-Q4_K_XL"),
        ("gemma-3-4b-it-UD-IQ1_M.gguf", "UD-IQ1_M"),
        ("Qwen3-0.6B-Q8_0.gguf", "Q8_0"),
        ("tinyllama-1.1b-chat-v1.0.Q5_K_S.gguf", "Q5_K_S"),
        ("SmolLM2-135M-Instruct.i1-IQ2_XXS.gguf", "IQ2_XXS"),
        ("stories260K-f32-00001-of-00002.gguf", "f32"),
        (
            "Meta-Llama-3.1-70B-Instruct-Q6_K_L/Meta-Llama-3.1-70B-Instruct-Q6_K_L-00001-of-00002.gguf",
            "Q6_K_L",
        ),
        ("mmproj-tinygemma3.gguf", None),
    ],
)
def test_parse_quant_reads_the_label(name: str, quant: str | None) -> None:
    assert parse_quant(name) == quant


def test_group_keeps_only_gguf_files_and_marks_projectors() -> None:
    _, entries = _entries(GEMMA3)

    assert len(entries) == 29
    assert [e.file for e in entries if e.mmproj] == [
        "mmproj-BF16.gguf",
        "mmproj-F16.gguf",
        "mmproj-F32.gguf",
    ]


def test_group_makes_one_entry_with_the_total_size_for_a_split_in_a_folder() -> None:
    _, entries = _entries(LLAMA70B)

    # 28 GGUF files: 18 single files and 5 splits of 2 parts.
    assert len(entries) == 23
    q8 = next(e for e in entries if e.quant == "Q8_0")
    assert q8.file == (
        "Meta-Llama-3.1-70B-Instruct-Q8_0/Meta-Llama-3.1-70B-Instruct-Q8_0-00001-of-00002.gguf"
    )
    assert q8.part_count == 2
    assert len(q8.parts) == 2
    assert q8.size_bytes == 39808940800 + 35166113792


def test_group_orders_the_parts_and_carries_size_and_digest() -> None:
    _, entries = _entries(STORIES)

    assert len(entries) == 1
    assert entries[0].parts == (
        RepoFile(
            "stories260K-f32-00001-of-00002.gguf",
            1003168,
            "7b273e1dbfab11dc67dce479deb5923fef27c39cbf56a20b3a928a47b77dab3c",
        ),
        RepoFile(
            "stories260K-f32-00002-of-00002.gguf",
            182400,
            "50d019817c2626eb9e8a41f361ff5bfa538757e6f708a3076cd3356354a75694",
        ),
    )


def test_group_does_not_mix_two_splits_with_the_same_name_and_different_totals() -> None:
    entries = group_repo_files(
        _files(
            ("m-Q4_0-00001-of-00002.gguf", 1),
            ("m-Q4_0-00002-of-00002.gguf", 1),
            ("m-Q4_0-00001-of-00003.gguf", 1),
        )
    )

    assert sorted((e.part_count, len(e.parts)) for e in entries) == [(2, 2), (3, 1)]


@pytest.mark.parametrize(
    ("quant", "file"),
    [
        # Each of these has longer or prefixed neighbours in the real list.
        ("Q4_K_M", "SmolLM2-135M-Instruct-Q4_K_M.gguf"),
        ("Q4_K_L", "SmolLM2-135M-Instruct-Q4_K_L.gguf"),
        ("Q4_0", "SmolLM2-135M-Instruct-Q4_0.gguf"),
        ("Q4_0_4_8", "SmolLM2-135M-Instruct-Q4_0_4_8.gguf"),
        ("Q2_K", "SmolLM2-135M-Instruct-Q2_K.gguf"),
        ("Q6_K", "SmolLM2-135M-Instruct-Q6_K.gguf"),
        ("q3_k_xl", "SmolLM2-135M-Instruct-Q3_K_XL.gguf"),
        ("iq4_xs", "SmolLM2-135M-Instruct-IQ4_XS.gguf"),
        ("F16", "SmolLM2-135M-Instruct-f16.gguf"),
    ],
)
def test_choose_model_matches_a_label_exactly(quant: str, file: str) -> None:
    repo, entries = _entries(SMOLLM2)

    assert choose_model(entries, repo=repo, quant=quant).file == file


@pytest.mark.parametrize("quant", ["Q4_K", "Q4", "Q4_K_M_L", "K_M", "IQ4", "Q4_XS", "XS"])
def test_choose_model_does_not_match_a_partial_label(quant: str) -> None:
    repo, entries = _entries(SMOLLM2)

    with pytest.raises(YyamaError, match=f"no model with the quantization '{quant}'"):
        choose_model(entries, repo=repo, quant=quant)


def test_choose_model_error_lists_the_choices_and_the_command_for_each() -> None:
    repo, entries = _entries(SMOLLM2)

    with pytest.raises(YyamaError) as error:
        choose_model(entries, repo=repo, quant="Q4")

    assert f"yyama pull {repo}:Q4_K_M" in error.value.message
    assert f"yyama pull {repo}:f16" in error.value.message
    assert "MiB" in error.value.message


def test_choose_model_prefers_the_plain_label_and_accepts_ud_when_it_is_the_only_one() -> None:
    repo, entries = _entries(GEMMA3)

    assert choose_model(entries, repo=repo, quant="Q4_K_M").file == "gemma-3-4b-it-Q4_K_M.gguf"
    assert choose_model(entries, repo=repo, quant="Q4_K_XL").file == "gemma-3-4b-it-UD-Q4_K_XL.gguf"
    assert (
        choose_model(entries, repo=repo, quant="ud-q4_k_xl").file == "gemma-3-4b-it-UD-Q4_K_XL.gguf"
    )
    assert choose_model(entries, repo=repo, quant="IQ4_XS").file == "gemma-3-4b-it-IQ4_XS.gguf"


def test_choose_model_chooses_a_projector_only_by_file_name() -> None:
    repo, entries = _entries(GEMMA3)

    # The repository has mmproj-F16.gguf and mmproj-F32.gguf, and no F16 or F32 model.
    for quant in ("F16", "F32"):
        with pytest.raises(YyamaError, match="no model with"):
            choose_model(entries, repo=repo, quant=quant)
    assert choose_model(entries, repo=repo, quant="BF16").file == "gemma-3-4b-it-BF16.gguf"
    projector = choose_model(entries, repo=repo, file="mmproj-F16.gguf")
    assert projector.mmproj
    assert projector.file == "mmproj-F16.gguf"


def test_choose_model_takes_the_only_model_and_ignores_the_projector() -> None:
    repo, entries = _entries(TINYGEMMA3)

    assert len(entries) == 2
    assert choose_model(entries, repo=repo).file == "tinygemma3-Q8_0.gguf"


def test_choose_model_takes_a_split_model_as_the_only_model() -> None:
    repo, entries = _entries(STORIES)

    chosen = choose_model(entries, repo=repo)

    assert [part.path for part in chosen.parts] == [
        "stories260K-f32-00001-of-00002.gguf",
        "stories260K-f32-00002-of-00002.gguf",
    ]


def test_choose_model_with_several_models_lists_each_with_its_command() -> None:
    repo, entries = _entries(TINYLLAMA)

    with pytest.raises(YyamaError) as error:
        choose_model(entries, repo=repo)

    message = error.value.message
    assert f"{repo} has 12 models." in message
    assert f"yyama pull {repo}:Q4_K_M" in message
    assert f"yyama pull {repo}:Q8_0" in message
    assert len(message.split("\n")) == 13


def test_choose_model_reads_labels_after_a_dot_and_after_the_i1_prefix() -> None:
    bloke_repo, bloke = _entries(TINYLLAMA)
    mrad_repo, mrad = _entries(MRADERMACHER)

    assert (
        choose_model(bloke, repo=bloke_repo, quant="Q4_K_M").file
        == "tinyllama-1.1b-chat-v1.0.Q4_K_M.gguf"
    )
    assert (
        choose_model(mrad, repo=mrad_repo, quant="Q4_K_M").file
        == "SmolLM2-135M-Instruct.i1-Q4_K_M.gguf"
    )
    assert (
        choose_model(mrad, repo=mrad_repo, quant="IQ3_XS").file
        == "SmolLM2-135M-Instruct.i1-IQ3_XS.gguf"
    )


def test_choose_model_selects_by_exact_file_name_and_a_split_by_any_part() -> None:
    repo, entries = _entries(LLAMA70B)

    exact = choose_model(entries, repo=repo, file="Meta-Llama-3.1-70B-Instruct-Q4_K_M.gguf")
    split = choose_model(
        entries, repo=repo, file="Meta-Llama-3.1-70B-Instruct-Q6_K-00002-of-00002.gguf"
    )

    assert exact.file == "Meta-Llama-3.1-70B-Instruct-Q4_K_M.gguf"
    assert split.file == (
        "Meta-Llama-3.1-70B-Instruct-Q6_K/Meta-Llama-3.1-70B-Instruct-Q6_K-00001-of-00002.gguf"
    )
    with pytest.raises(YyamaError, match="has no GGUF file"):
        choose_model(entries, repo=repo, file="meta-llama-3.1-70b-instruct-q4_k_m.gguf")
    with pytest.raises(YyamaError, match="not both"):
        choose_model(entries, repo=repo, quant="Q8_0", file="x.gguf")


def test_choose_model_selects_a_split_model_by_its_quantization() -> None:
    repo, entries = _entries(LLAMA70B)

    chosen = choose_model(entries, repo=repo, quant="Q6_K")

    assert [part.path for part in chosen.parts] == [
        "Meta-Llama-3.1-70B-Instruct-Q6_K/Meta-Llama-3.1-70B-Instruct-Q6_K-00001-of-00002.gguf",
        "Meta-Llama-3.1-70B-Instruct-Q6_K/Meta-Llama-3.1-70B-Instruct-Q6_K-00002-of-00002.gguf",
    ]


def test_choose_model_asks_for_the_path_when_two_files_have_one_name() -> None:
    entries = group_repo_files(_files(("a/m-Q4_0.gguf", 1), ("b/m-Q4_0.gguf", 1)))

    with pytest.raises(YyamaError, match="more than one file named") as error:
        choose_model(entries, repo="u/r", file="m-Q4_0.gguf")

    assert "yyama pull u/r --file a/m-Q4_0.gguf" in error.value.message


def test_choose_model_refuses_a_split_model_with_a_missing_part() -> None:
    entries = group_repo_files(_files(("m-Q4_0-00001-of-00003.gguf", 10)))

    with pytest.raises(YyamaError, match="only 1 of the 3 parts"):
        choose_model(entries, repo="user/repo")


def test_choose_model_fails_when_the_repository_has_no_model() -> None:
    entries = group_repo_files(_files(("README.md", 10), ("mmproj-F16.gguf", 10)))

    with pytest.raises(YyamaError, match="has no GGUF model file"):
        choose_model(entries, repo="user/repo")


def test_choose_projector_prefers_f16_then_bf16_then_f32() -> None:
    repo, entries = _entries(GEMMA3)

    assert choose_projector(entries, repo=repo) is not None
    first = choose_projector(entries, repo=repo)
    assert first is not None
    assert first.file == "mmproj-F16.gguf"
    no_f16 = [e for e in entries if e.file != "mmproj-F16.gguf"]
    second = choose_projector(no_f16, repo=repo)
    assert second is not None
    assert second.file == "mmproj-BF16.gguf"
    only_f32 = [e for e in no_f16 if e.file != "mmproj-BF16.gguf"]
    third = choose_projector(only_f32, repo=repo)
    assert third is not None
    assert third.file == "mmproj-F32.gguf"


def test_choose_projector_takes_the_first_by_name_when_no_label_is_preferred() -> None:
    entries = group_repo_files(
        _files(("mmproj-model-Q8_0.gguf", 10), ("mmproj-model-Q4_0.gguf", 10), ("m-Q4_K_M.gguf", 9))
    )

    chosen = choose_projector(entries, repo="u/r")

    assert chosen is not None
    assert chosen.file == "mmproj-model-Q4_0.gguf"


def test_choose_projector_returns_none_for_a_repository_with_no_projector() -> None:
    entries = group_repo_files(_files(("model-Q4_K_M.gguf", 100)))

    assert choose_projector(entries, repo="u/r") is None


def test_choose_projector_by_file_name_refuses_a_name_that_is_no_projector() -> None:
    repo, entries = _entries(GEMMA3)

    chosen = choose_projector(entries, repo=repo, file="mmproj-F32.gguf")

    assert chosen is not None
    assert chosen.file == "mmproj-F32.gguf"
    with pytest.raises(YyamaError, match=r"has no projector 'gemma-3-4b-it-BF16\.gguf'"):
        choose_projector(entries, repo=repo, file="gemma-3-4b-it-BF16.gguf")


def test_choose_projector_refuses_a_projector_with_a_missing_part() -> None:
    entries = group_repo_files(_files(("mmproj-F16-00001-of-00002.gguf", 10)))

    with pytest.raises(YyamaError, match="only 1 of the 2 parts"):
        choose_projector(entries, repo="u/r")
