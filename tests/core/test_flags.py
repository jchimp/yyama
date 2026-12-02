import re

import pytest

from yyama.core.errors import YyamaError
from yyama.core.flags import (
    FLAG_GROUPS,
    FLAGS,
    LLAMA_CPP_RELEASE_CHECKED,
    ChoiceType,
    FlagSpec,
    find_flag,
    flag_args,
    flag_name,
    flag_value_error,
    merge_flags,
    parse_flag_assignment,
    parse_flag_value,
    validate_profile_flags,
)


def spec(name: str) -> FlagSpec:
    found = find_flag(name)
    assert found is not None, f"No flag {name} in the catalog."
    return found


class TestCatalog:
    def test_has_the_23_flags_of_the_prd_in_order(self) -> None:
        assert [item.name for item in FLAGS] == [
            "temp",
            "top-k",
            "top-p",
            "min-p",
            "repeat-penalty",
            "presence-penalty",
            "seed",
            "n-predict",
            "reasoning",
            "reasoning-budget",
            "jinja",
            "alias",
            "n-cpu-moe",
            "flash-attn",
            "cache-type-k",
            "cache-type-v",
            "batch-size",
            "ubatch-size",
            "parallel",
            "load-mode",
            "spec-type",
            "spec-draft-n-max",
            "n-gpu-layers-draft",
        ]

    def test_names_are_unique_and_labels_fit_the_form(self) -> None:
        names = [item.name for item in FLAGS]
        assert len(set(names)) == len(names)
        for item in FLAGS:
            assert len(item.label) <= 18, item.name
            assert re.fullmatch(r"[a-z][a-z-]*", item.name)
            assert item.help.endswith(".")

    def test_groups_are_in_form_order(self) -> None:
        groups = [item.group for item in FLAGS]
        first_seen = list(dict.fromkeys(groups))
        assert first_seen == list(FLAG_GROUPS)

    def test_names_the_checked_release(self) -> None:
        assert re.fullmatch(r"b\d+", LLAMA_CPP_RELEASE_CHECKED)

    def test_unknown_flag_is_none(self) -> None:
        assert find_flag("mlock") is None


class TestParseFlagValue:
    @pytest.mark.parametrize(
        ("name", "text", "expected"),
        [
            ("temp", " 1.0 ", 1.0),
            ("temp", ".5", 0.5),
            ("min-p", "0.0", 0.0),
            ("top-k", "0", 0),
            ("seed", "-1", -1),
            ("flash-attn", "ON", "on"),
            ("jinja", "off", "off"),
            ("n-gpu-layers-draft", "99", 99),
            ("n-gpu-layers-draft", "ALL", "all"),
            ("alias", "inkling-2-mini-ud", "inkling-2-mini-ud"),
            ("cache-type-k", "q8_0", "q8_0"),
            ("load-mode", "mmap+mlock", "mmap+mlock"),
            ("presence-penalty", "-0.5", -0.5),
            ("repeat-penalty", "0.01", 0.01),
            ("repeat-penalty", "1.0", 1.0),
            ("parallel", "-1", -1),
            ("parallel", "4", 4),
        ],
    )
    def test_reads_numbers_words_and_texts(self, name: str, text: str, expected: object) -> None:
        value = parse_flag_value(spec(name), text)
        assert value == expected
        assert type(value) is type(expected)

    @pytest.mark.parametrize(
        ("name", "text", "message"),
        [
            ("temp", "-1", "The value of --temp must be a number, 0 or more."),
            ("top-p", "1.5", "The value of --top-p must be a number from 0 to 1."),
            ("top-k", "1.5", "a whole number, 0 or more"),
            ("top-k", "1e3", "a whole number"),
            ("top-k", "1_000", "a whole number"),
            ("top-k", "", "a whole number"),
            ("temp", "inf", "a number"),
            ("temp", "nan", "a number"),
            ("flash-attn", "yes", "one of on, off, auto"),
            ("jinja", "true", "on or off"),
            ("n-gpu-layers-draft", "-1", "'auto' or 'all'"),
            ("alias", "  ", "a text"),
            ("cache-type-v", "q2_k", "one of f32, f16"),
            # llama-server b12774 refuses both at start: "must be finite and greater than 0"
            # and "invalid value for n_parallel".
            ("repeat-penalty", "0", "a number greater than 0"),
            ("repeat-penalty", "-1", "a number greater than 0"),
            ("parallel", "0", "a whole number, -1 or more, but not 0"),
            ("parallel", "-2", "a whole number, -1 or more, but not 0"),
        ],
    )
    def test_refuses_what_llama_server_refuses(self, name: str, text: str, message: str) -> None:
        with pytest.raises(YyamaError, match=re.escape(message)):
            parse_flag_value(spec(name), text)


class TestFlagValueError:
    def test_refuses_a_bool_for_a_number(self) -> None:
        assert flag_value_error(spec("temp"), True) is not None
        assert flag_value_error(spec("top-k"), False) is not None

    def test_accepts_an_int_for_a_float_flag(self) -> None:
        assert flag_value_error(spec("temp"), 1) is None

    def test_refuses_a_float_for_an_int_flag(self) -> None:
        assert flag_value_error(spec("top-k"), 1.0) is not None

    def test_choice_values_are_tuples(self) -> None:
        assert isinstance(spec("reasoning").type, ChoiceType)


class TestParseFlagAssignment:
    def test_reads_name_and_value(self) -> None:
        assert parse_flag_assignment("temp=0.7") == ("temp", 0.7)
        assert parse_flag_assignment("--top-p=1.0") == ("top-p", 1.0)
        assert parse_flag_assignment("alias=a=b") == ("alias", "a=b")

    def test_refuses_a_text_with_no_equals(self) -> None:
        with pytest.raises(YyamaError, match="Expected <flag>=<value>"):
            parse_flag_assignment("temp")
        with pytest.raises(YyamaError, match="Expected <flag>=<value>"):
            parse_flag_assignment("=1")

    def test_refuses_a_flag_with_no_field_and_lists_the_known_flags(self) -> None:
        with pytest.raises(YyamaError) as caught:
            parse_flag_assignment("mlock=on")
        assert caught.value.message.startswith(
            "'mlock' is not a flag with a profile field. Known flags: temp, top-k,"
        )
        assert caught.value.hint is not None
        assert "after '--'" in caught.value.hint


class TestFlagName:
    def test_accepts_the_name_with_or_without_dashes(self) -> None:
        assert flag_name("--temp") == "temp"
        assert flag_name(" top-k ") == "top-k"

    def test_refuses_an_unknown_name(self) -> None:
        with pytest.raises(YyamaError, match="not a flag with a profile field"):
            flag_name("mlock")


class TestFlagArgs:
    def test_gives_the_arguments_in_catalog_order(self) -> None:
        flags = {"jinja": "on", "n-cpu-moe": 10, "temp": 1.0, "top-k": 0, "n-gpu-layers-draft": 99}
        assert flag_args(flags) == [
            "--temp",
            "1.0",
            "--top-k",
            "0",
            "--jinja",
            "--n-cpu-moe",
            "10",
            "--n-gpu-layers-draft",
            "99",
        ]

    def test_gives_the_no_form_of_a_toggle_that_is_off(self) -> None:
        assert flag_args({"jinja": "off"}) == ["--no-jinja"]

    def test_gives_nothing_for_no_flags(self) -> None:
        assert flag_args(None) == []
        assert flag_args({}) == []


class TestValidateProfileFlags:
    def test_accepts_valid_values(self) -> None:
        assert validate_profile_flags({"temp": 0.7, "jinja": "on"}) == {"temp": 0.7, "jinja": "on"}

    def test_refuses_an_unknown_flag_and_a_bad_value_in_one_message(self) -> None:
        with pytest.raises(ValueError, match="mlock") as caught:
            validate_profile_flags({"mlock": "on", "top-p": 2})
        assert "Move it to the extra arguments" in str(caught.value)
        assert "The value of --top-p must be a number from 0 to 1." in str(caught.value)


class TestMergeFlags:
    def test_sets_and_removes_values_and_keeps_the_others(self) -> None:
        current = {"temp": 1.0, "top-k": 0, "seed": 4}
        merged = merge_flags(current, [("temp", 0.5)], ["top-k"])
        assert merged == {"temp": 0.5, "seed": 4}
        assert current == {"temp": 1.0, "top-k": 0, "seed": 4}

    def test_gives_empty_flags_when_none_is_left(self) -> None:
        assert merge_flags({"temp": 1.0}, [], ["temp"]) == {}
        assert merge_flags(None, [], []) == {}

    def test_refuses_a_name_in_set_and_unset(self) -> None:
        with pytest.raises(YyamaError, match="--set and --unset both name 'temp'"):
            merge_flags(None, [("temp", 1.0)], ["temp"])
