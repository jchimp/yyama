"""Tests of the pure parts of the Profiles tab: extra-argument lines and form checks."""

from pathlib import Path

import pytest

from yyama.core.flags import FLAGS
from yyama.core.schemas import Profile
from yyama.profiles.rules import KEEP, BrokenProfile, ProfileRow
from yyama.tui.screens.profiles_args import format_arg_line, parse_arg_line
from yyama.tui.screens.profiles_model import (
    CTX_SIZE,
    EXTRA_ARGS,
    GPU_LAYERS,
    HOST,
    MODEL,
    NAME,
    PORT,
    THREADS,
    FormContext,
    changes_between,
    field_errors,
    flag_field_id,
    free_name,
    initial_values,
    list_items,
    name_error,
    preview_profile,
    profile_from,
    settings_text,
)


def args(line: str) -> list[str]:
    parsed = parse_arg_line(line)
    assert parsed.error is None
    return parsed.args


def test_an_empty_line_gives_no_argument() -> None:
    assert args("") == []
    assert args("   ") == []


def test_spaces_divide_and_quotes_keep_spaces() -> None:
    assert args("  --jinja   --parallel 2 ") == ["--jinja", "--parallel", "2"]
    assert args('--alias "my model"') == ["--alias", "my model"]
    assert args("--alias 'my model'") == ["--alias", "my model"]
    assert args('--x="a b"c') == ["--x=a bc"]


def test_escapes_work_inside_double_quotes_only() -> None:
    assert args(r'"say \"hi\" \\ done"') == ['say "hi" \\ done']
    # A backslash is a normal character elsewhere, so a Windows path needs no escape.
    assert args(r"--mmproj C:\models\mmproj.gguf") == ["--mmproj", "C:\\models\\mmproj.gguf"]
    assert args(r'--mmproj "C:\my models\mmproj.gguf"') == [
        "--mmproj",
        "C:\\my models\\mmproj.gguf",
    ]
    assert args(r"'\"'") == ['\\"']


def test_a_pair_of_quotes_is_an_empty_argument() -> None:
    assert args('--api-key ""') == ["--api-key", ""]
    assert args("''") == [""]


@pytest.mark.parametrize(("line", "quote"), [('--alias "my model', '"'), ("--alias 'my", "'")])
def test_a_quote_that_is_not_closed_is_an_error_that_names_it(line: str, quote: str) -> None:
    parsed = parse_arg_line(line)
    assert parsed.error == f"A quote ({quote}) is opened and not closed."
    assert parsed.args == []


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--jinja", "--parallel", "2"],
        ["--alias", "my model"],
        ["--api-key", ""],
        ["it's here"],
        ['say "hi"', "back\\slash"],
        ["C:\\models\\a b.gguf"],
    ],
)
def test_a_formatted_line_reads_back_to_the_same_arguments(arguments: list[str]) -> None:
    assert args(format_arg_line(arguments)) == arguments


def test_plain_arguments_get_no_quotes() -> None:
    assert format_arg_line(["--jinja", "--parallel", "2"]) == "--jinja --parallel 2"
    assert format_arg_line(["--alias", "my model"]) == "--alias 'my model'"
    assert format_arg_line(["--api-key", ""]) == "--api-key ''"
    assert format_arg_line(["it's here"]) == '"it\'s here"'


CONTEXT = FormContext(None, ("fast", "Main"), ("smol", "big"))


def values(**changes: str) -> dict[str, str]:
    base = initial_values(None, model="smol", projector="", taken_names=(), preset=False)
    base[NAME] = "new"
    return {**base, **changes}


def test_a_valid_form_has_no_error() -> None:
    assert field_errors(values(), CONTEXT) == {}


def test_the_messages_name_the_field_and_the_rule() -> None:
    errors = field_errors(
        values(
            **{
                NAME: "",
                MODEL: "",
                HOST: " ",
                PORT: "0",
                CTX_SIZE: "-1",
                GPU_LAYERS: "many",
                THREADS: "x",
                "flag-temp": "hot",
                "flag-reasoning": "maybe",
                "flag-top-p": "1.5",
                EXTRA_ARGS: "'open",
            }
        ),
        CONTEXT,
    )
    assert list(errors) == [
        NAME,
        MODEL,
        HOST,
        PORT,
        CTX_SIZE,
        GPU_LAYERS,
        THREADS,
        "flag-temp",
        "flag-top-p",
        "flag-reasoning",
        EXTRA_ARGS,
    ]
    assert errors[NAME] == "Type a name for the profile."
    assert errors[PORT] == "The port must be a whole number from 1 to 65535."
    assert errors[CTX_SIZE] == "The context size must be a whole number, 1 or more."
    assert errors[THREADS] == "The number of threads must be a whole number, 1 or more."
    assert errors[GPU_LAYERS].startswith("The number of GPU layers must be a whole number")
    assert errors["flag-top-p"] == "The value of --top-p must be a number from 0 to 1."
    assert errors["flag-reasoning"] == "The value of --reasoning must be one of on, off, auto."


def test_a_name_must_follow_the_rule_and_be_free_without_regard_to_case() -> None:
    assert name_error("Fast", ("fast",)) == "A profile named 'fast' exists already."
    assert name_error("a b", ()) is not None
    assert name_error("ok-1.2_x", ("other",)) is None


def test_the_model_of_an_edited_profile_may_be_gone_but_a_new_one_may_not() -> None:
    current = Profile(name="old", model="gone")
    edit = FormContext(current, ("old",), ("smol",))
    assert field_errors(values(**{MODEL: "gone"}), edit) == {}
    assert field_errors(values(**{MODEL: "gone"}), CONTEXT)[MODEL].startswith("No local model")
    assert NAME not in field_errors(values(**{NAME: ""}), edit)


def test_free_name_counts_up_and_ignores_case() -> None:
    assert free_name("smol", ()) == "smol"
    assert free_name("smol", ("SMOL",)) == "smol-2"
    assert free_name("smol", ("smol", "smol-2")) == "smol-3"


def test_the_start_texts_of_a_profile_read_back_to_the_same_profile() -> None:
    profile = Profile(
        name="p",
        model="smol",
        install="b1",
        host="0.0.0.0",
        port=9000,
        ctx_size=4096,
        gpu_layers="auto",
        threads=4,
        mmproj="v",
        draft_model="d",
        flags={"temp": 0.5, "top-k": 10, "flash-attn": "on", "alias": "x y"},
        extra_args=["--a", "b c"],
    )
    texts = initial_values(profile, model="", projector="", taken_names=(), preset=False)
    assert texts["flag-temp"] == "0.5"
    assert profile_from(texts) == profile
    # Every flag of the catalog has a text.
    assert all(flag_field_id(spec) in texts for spec in FLAGS)


def test_changes_hold_only_what_differs() -> None:
    current = Profile(name="p", model="smol", port=1, flags={"temp": 0.5, "top-k": 5})
    new = current.model_copy(
        update={"port": None, "flags": {"temp": 0.6}, "extra_args": ["--x"], "threads": 2}
    )
    changes = changes_between(current, new)
    assert changes.port is None
    assert changes.threads == 2
    assert changes.set_flags == {"temp": 0.6}
    assert changes.unset_flags == ("top-k",)
    assert changes.extra_args == ["--x"]
    assert changes.model is KEEP
    assert changes.host is KEEP
    assert changes.changed_fields() == ["port", "threads", "extra_args", "flags"]
    assert changes_between(current, current).changed_fields() == []


def test_the_preview_profile_needs_a_valid_form_but_not_a_name() -> None:
    assert preview_profile(values(**{NAME: ""}), CONTEXT) is not None
    assert preview_profile(values(**{PORT: "x"}), CONTEXT) is None


def test_settings_text_counts_flags_and_arguments() -> None:
    assert settings_text(Profile(name="p", model="m")) == "defaults"
    profile = Profile(
        name="p", model="m", ctx_size=8, gpu_layers="all", flags={"temp": 1.0}, extra_args=["a"]
    )
    assert settings_text(profile) == "ctx 8, ngl all, 1 flag, +1 arg"


def test_the_list_sorts_profiles_and_broken_files_together() -> None:
    rows = [
        ProfileRow(Profile(name="b", model="m"), False, False),
        ProfileRow(Profile(name="Z", model="m"), False, False),
    ]
    broken = [BrokenProfile("a", Path("a.toml"), "bad")]
    assert [item.name for item in list_items(rows, broken)] == ["a", "b", "Z"]
