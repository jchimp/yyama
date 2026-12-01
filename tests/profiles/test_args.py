from pathlib import Path

import pytest

from tests.profiles.support import absolute
from yyama.core.schemas import Profile
from yyama.profiles.args import build_args, preview_args

MODEL = absolute("models", "qwen.gguf")
MMPROJ = absolute("models", "mmproj-F16.gguf")
DRAFT = absolute("models", "draft.gguf")


def make(**fields: object) -> Profile:
    return Profile.model_validate({"name": "p", "model": "qwen", **fields})


def test_minimal_profile() -> None:
    assert build_args(make(), model_path=MODEL, port=8080) == [
        "-m",
        str(MODEL),
        "--host",
        "127.0.0.1",
        "--port",
        "8080",
        "--metrics",
    ]


def test_full_profile_in_reference_order_with_extra_args_last() -> None:
    profile = make(
        mmproj="proj",
        draft_model="draft",
        host="0.0.0.0",
        port=9000,
        ctx_size=8192,
        gpu_layers=99,
        threads=8,
        flags={"temp": 0.7, "jinja": "on", "flash-attn": "on"},
        extra_args=["--alias", "my model", "-c", "1"],
    )
    args = build_args(profile, model_path=MODEL, port=9001, mmproj_path=MMPROJ, draft_path=DRAFT)
    assert args == [
        "-m",
        str(MODEL),
        "--mmproj",
        str(MMPROJ),
        "--model-draft",
        str(DRAFT),
        "--host",
        "0.0.0.0",
        "--port",
        "9001",
        "-c",
        "8192",
        "-ngl",
        "99",
        "-t",
        "8",
        "--temp",
        "0.7",
        "--jinja",
        "--flash-attn",
        "on",
        "--metrics",
        "--alias",
        "my model",
        "-c",
        "1",
    ]


def test_off_toggle_and_layer_words() -> None:
    args = build_args(make(gpu_layers="all", flags={"jinja": "off"}), model_path=MODEL, port=1)
    assert "--no-jinja" in args
    assert args[args.index("-ngl") + 1] == "all"


def test_metrics_is_not_passed_twice() -> None:
    args = build_args(make(extra_args=["--metrics"]), model_path=MODEL, port=8080)
    assert args.count("--metrics") == 1
    assert args[-1] == "--metrics"


def test_empty_fields_are_not_passed() -> None:
    args = build_args(make(), model_path=MODEL, port=8080)
    for flag in ("-c", "-ngl", "-t", "--mmproj", "--model-draft", "--temp"):
        assert flag not in args


def test_refuses_a_relative_path() -> None:
    with pytest.raises(ValueError, match="must be absolute"):
        build_args(make(), model_path=Path("qwen.gguf"), port=8080)


def test_refuses_a_projector_path_that_does_not_match_the_profile() -> None:
    with pytest.raises(ValueError, match="projector path"):
        build_args(make(mmproj="proj"), model_path=MODEL, port=8080)
    with pytest.raises(ValueError, match="projector path"):
        build_args(make(), model_path=MODEL, port=8080, mmproj_path=MMPROJ)


def test_refuses_a_draft_path_that_does_not_match_the_profile() -> None:
    with pytest.raises(ValueError, match="draft model path"):
        build_args(make(draft_model="d"), model_path=MODEL, port=8080)


@pytest.mark.parametrize("port", [0, 65536, -1])
def test_refuses_a_bad_port(port: int) -> None:
    with pytest.raises(ValueError, match="port"):
        build_args(make(), model_path=MODEL, port=port)


def test_preview_uses_placeholders() -> None:
    assert preview_args(make(mmproj="proj", draft_model="d"))[:8] == [
        "-m",
        "<model-path>",
        "--mmproj",
        "<mmproj-path>",
        "--model-draft",
        "<draft-model-path>",
        "--host",
        "127.0.0.1",
    ]
    assert preview_args(make())[5] == "<port>"
    assert preview_args(make(port=9000))[5] == "9000"
