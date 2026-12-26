import json
from collections.abc import Callable

import pytest

from tests.profiles.support import add_install, add_model, add_server
from tests.support import CliResult, PromptAnswers
from yyama.core.paths import Paths
from yyama.core.store import profile_exists, read_config, read_profile

type Cli = Callable[..., CliResult]


@pytest.fixture
def seeded(paths: Paths) -> Paths:
    add_model(paths, "qwen")
    add_model(paths, "other")
    add_model(paths, "proj", kind="mmproj")
    add_install(paths, "b1-cpu")
    return paths


class TestCreate:
    def test_creates_with_fields_and_flags(self, cli: Cli, seeded: Paths) -> None:
        result = cli(
            "profile", "create", "fast", "--model", "qwen", "--port", "9000", "--ctx-size",
            "4096", "--gpu-layers", "all", "--threads", "4", "--mmproj", "proj", "--set",
            "temp=0.7", "--set", "jinja=on",
        )  # fmt: skip
        assert result.exit_code == 0, result.stderr
        assert result.stdout.startswith("Created profile 'fast'")
        profile = read_profile(seeded, "fast")
        assert (profile.port, profile.ctx_size, profile.gpu_layers) == (9000, 4096, "all")
        assert profile.flags == {"temp": 0.7, "jinja": "on"}
        assert profile.extra_args == []

    def test_words_after_double_dash_are_extra_args_unchanged(
        self, cli: Cli, seeded: Paths
    ) -> None:
        result = cli(
            "profile", "create", "fast", "--model", "qwen", "--",
            "--jinja", "--alias", "my model", "-c", "1", "--model", "x",
        )  # fmt: skip
        assert result.exit_code == 0, result.stderr
        assert read_profile(seeded, "fast").extra_args == [
            "--jinja",
            "--alias",
            "my model",
            "-c",
            "1",
            "--model",
            "x",
        ]

    def test_options_may_come_after_the_name_and_before_double_dash(
        self, cli: Cli, seeded: Paths
    ) -> None:
        result = cli("profile", "create", "--model", "qwen", "fast", "--port", "9", "--", "-v")
        assert result.exit_code == 0, result.stderr
        assert read_profile(seeded, "fast").extra_args == ["-v"]

    def test_a_word_without_double_dash_is_an_error(self, cli: Cli, seeded: Paths) -> None:
        result = cli("profile", "create", "fast", "--model", "qwen", "--jinja-typo-word")
        assert result.exit_code != 0
        result = cli("profile", "create", "fast", "--model", "qwen", "stray")
        assert result.exit_code == 1
        assert "Unexpected argument 'stray'" in result.stderr
        assert "after '--'" in result.stderr
        assert not profile_exists(seeded, "fast")

    def test_unknown_model_is_an_error_with_the_known_aliases(
        self, cli: Cli, seeded: Paths
    ) -> None:
        result = cli("profile", "create", "fast", "--model", "nope")
        assert result.exit_code == 1
        assert "No local model has the alias 'nope'" in result.stderr
        assert "Known aliases: other, qwen." in result.stderr

    def test_warns_when_the_model_file_is_missing(self, cli: Cli, paths: Paths) -> None:
        add_model(paths, "gone", create_file=False)
        result = cli("profile", "create", "fast", "--model", "gone")
        assert result.exit_code == 0
        assert "Warning: the file of the model 'gone' was not found" in result.stderr

    def test_model_is_required(self, cli: Cli, seeded: Paths) -> None:
        assert cli("profile", "create", "fast").exit_code == 2

    @pytest.mark.parametrize(
        "bad",
        [["--port", "0"], ["--gpu-layers", "lots"], ["--set", "nope=1"], ["--set", "temp"]],
    )
    def test_bad_values_are_refused(self, cli: Cli, seeded: Paths, bad: list[str]) -> None:
        result = cli("profile", "create", "fast", "--model", "qwen", *bad)
        assert result.exit_code != 0
        assert not profile_exists(seeded, "fast")

    def test_existing_name_is_refused(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "fast", "--model", "qwen")
        result = cli("profile", "create", "fast", "--model", "qwen")
        assert result.exit_code == 1
        assert "exists already" in result.stderr


class TestEdit:
    def test_changes_fields_and_reports_them(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen", "--port", "9000", "--mmproj", "proj")
        result = cli(
            "profile", "edit", "p", "--model", "other", "--no-port", "--no-mmproj", "--threads", "2"
        )
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "Updated profile 'p': model, port, threads, mmproj.\n"
        profile = read_profile(seeded, "p")
        assert (profile.model, profile.port, profile.mmproj, profile.threads) == (
            "other",
            None,
            None,
            2,
        )

    def test_set_and_unset_keep_the_other_flags(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen", "--set", "temp=0.7", "--set", "top-k=5")
        result = cli("profile", "edit", "p", "--set", "top-p=0.9", "--unset", "temp")
        assert result.exit_code == 0, result.stderr
        assert read_profile(seeded, "p").flags == {"top-k": 5, "top-p": 0.9}

    def test_no_draft_model(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen", "--draft-model", "other")
        assert cli("profile", "edit", "p", "--no-draft-model").exit_code == 0
        assert read_profile(seeded, "p").draft_model is None

    def test_double_dash_replaces_and_a_lone_double_dash_clears_extra_args(
        self, cli: Cli, seeded: Paths
    ) -> None:
        cli("profile", "create", "p", "--model", "qwen", "--", "--a")
        assert cli("profile", "edit", "p", "--", "--b", "--c").exit_code == 0
        assert read_profile(seeded, "p").extra_args == ["--b", "--c"]
        assert cli("profile", "edit", "p", "--").exit_code == 0
        assert read_profile(seeded, "p").extra_args == []

    def test_a_word_without_double_dash_is_an_error(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "edit", "p", "stray", "--threads", "2")
        assert result.exit_code == 1
        assert "Unexpected argument" in result.stderr

    def test_nothing_to_change_is_an_error(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "edit", "p")
        assert result.exit_code == 1
        assert "Nothing to change." in result.stderr

    def test_an_option_and_its_clear_twin_conflict(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "edit", "p", "--port", "9", "--no-port")
        assert result.exit_code == 1
        assert "--port and --no-port" in result.stderr

    def test_unset_of_an_unknown_flag_is_refused(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "edit", "p", "--unset", "nope")
        assert result.exit_code == 1
        assert "not a flag with a profile field" in result.stderr

    def test_warns_about_a_missing_model_file_only_when_the_model_changes(
        self, cli: Cli, seeded: Paths
    ) -> None:
        add_model(seeded, "gone", create_file=False)
        cli("profile", "create", "p", "--model", "gone")
        assert "Warning" not in cli("profile", "edit", "p", "--threads", "2").stderr
        assert "was not found" in cli("profile", "edit", "p", "--model", "gone").stderr


class TestShow:
    def test_shows_fields_and_arguments(self, cli: Cli, seeded: Paths) -> None:
        cli(
            "profile", "create", "p", "--model", "qwen", "--ctx-size", "4096", "--set",
            "temp=0.7", "--", "--alias", "my model",
        )  # fmt: skip
        result = cli("profile", "show", "p")
        assert result.exit_code == 0, result.stderr
        lines = result.stdout.splitlines()
        assert "gpu-layers:  (llama-server default)" in lines
        assert "threads:     (llama-server default)" in lines
        assert "ctx-size:    4096" in lines
        assert "flags:       temp=0.7" in lines
        assert "default:     no" in lines
        assert lines[-1] == (
            "  -m <model-path> --host 127.0.0.1 --port <port> -c 4096 --temp 0.7 --metrics "
            '--alias "my model"'
        )

    def test_missing_profile(self, cli: Cli, seeded: Paths) -> None:
        result = cli("profile", "show", "nope")
        assert result.exit_code == 1
        assert "There is no profile 'nope'" in result.stderr


class TestList:
    def test_empty(self, cli: Cli, paths: Paths) -> None:
        for command in (("list",), ("profile", "list")):
            result = cli(*command)
            assert result.exit_code == 0
            assert result.stdout.startswith("No profiles.")

    def test_table_with_default_and_running(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "a", "--model", "qwen", "--port", "9000")
        cli("profile", "create", "b", "--model", "other")
        cli("profile", "default", "a")
        add_server(seeded, "b")
        top = cli("list")
        assert top.exit_code == 0
        assert top.stdout == cli("profile", "list").stdout
        # Rich draws the lines of the header row heavy, but light on a Windows console that
        # cannot show the heavy ones.
        lines = top.stdout.replace("┃", "│").splitlines()
        rows = [[cell.strip() for cell in line.split("│")] for line in lines]
        assert rows[0] == ["Name", "Model", "Port", "Status", "Default"]
        assert rows[2] == ["a", "qwen", "9000", "stopped", "yes"]
        assert rows[3] == ["b", "other", "auto", "running", "no"]

    def test_json(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "a", "--model", "qwen", "--set", "temp=0.7")
        cli("profile", "default", "a")
        add_server(seeded, "a")
        data = json.loads(cli("list", "--json").stdout)
        assert data["default_profile"] == "a"
        assert data["broken"] == []
        assert data["profiles"] == [
            {
                "name": "a",
                "model": "qwen",
                "host": "127.0.0.1",
                "flags": {"temp": 0.7},
                "extra_args": [],
                "default": True,
                "running": True,
            }
        ]

    def test_a_broken_file_is_reported_and_the_exit_code_is_not_zero(
        self, cli: Cli, seeded: Paths
    ) -> None:
        cli("profile", "create", "a", "--model", "qwen")
        seeded.profile_file("broken").write_text("port = 'x'\n", encoding="utf-8")
        result = cli("list")
        assert result.exit_code == 1
        assert "a  " in result.stdout
        assert "broken.toml is not valid" in result.stderr
        assert "1 profile file(s) are not valid." in result.stderr


class TestRename:
    def test_renames_and_moves_the_default(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "old", "--model", "qwen")
        cli("profile", "default", "old")
        result = cli("profile", "rename", "old", "new")
        assert result.exit_code == 0, result.stderr
        assert result.stdout.splitlines() == [
            "Renamed profile 'old' to 'new'.",
            "The default profile is now 'new'.",
        ]
        assert read_config(seeded).default_profile == "new"

    def test_refuses_a_running_profile(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "live", "--model", "qwen")
        add_server(seeded, "live")
        result = cli("profile", "rename", "live", "x")
        assert result.exit_code == 1
        assert "Cannot rename the profile 'live'" in result.stderr
        assert "yyama stop live" in result.stderr


class TestRm:
    def test_asks_and_deletes(self, cli: Cli, seeded: Paths, answer_prompts: PromptAnswers) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "rm", "p")
        assert result.exit_code == 0, result.stderr
        assert answer_prompts.questions == ["Delete profile 'p'?"]
        assert not profile_exists(seeded, "p")

    def test_no_answer_keeps_the_profile(
        self, cli: Cli, seeded: Paths, answer_prompts: PromptAnswers
    ) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        answer_prompts.reply = False
        result = cli("profile", "rm", "p")
        assert result.exit_code == 1
        assert "Not confirmed" in result.stderr
        assert profile_exists(seeded, "p")

    def test_yes_skips_the_question_and_clears_the_default(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        cli("profile", "default", "p")
        result = cli("profile", "rm", "p", "--yes")
        assert result.exit_code == 0, result.stderr
        assert "No default profile is set now." in result.stdout
        assert read_config(seeded).default_profile is None

    def test_without_a_terminal_and_without_yes_it_is_an_error(
        self, cli: Cli, seeded: Paths
    ) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        result = cli("profile", "rm", "p")
        assert result.exit_code == 1
        assert "--yes" in result.stderr
        assert profile_exists(seeded, "p")

    def test_dry_run_changes_nothing_and_wins_over_yes(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "p", "--model", "qwen")
        cli("profile", "default", "p")
        result = cli("profile", "rm", "p", "--dry-run", "--yes")
        assert result.exit_code == 0
        assert "Would delete profile 'p'" in result.stdout
        assert "default profile" in result.stdout
        assert "Dry run: nothing was changed." in result.stdout
        assert profile_exists(seeded, "p")
        assert read_config(seeded).default_profile == "p"

    def test_running_profile_is_refused_also_for_a_dry_run(self, cli: Cli, seeded: Paths) -> None:
        cli("profile", "create", "live", "--model", "qwen")
        add_server(seeded, "live")
        for extra in ("--dry-run", "--yes"):
            result = cli("profile", "rm", "live", extra)
            assert result.exit_code == 1
            assert "Cannot delete the profile 'live'" in result.stderr
        assert profile_exists(seeded, "live")


class TestDefault:
    def test_sets_and_shows(self, cli: Cli, seeded: Paths) -> None:
        assert cli("profile", "default").stdout == "No default profile is set.\n"
        cli("profile", "create", "p", "--model", "qwen")
        assert cli("profile", "default", "p").stdout == "The default profile is now 'p'.\n"
        assert cli("profile", "default").stdout == "p\n"

    def test_refuses_a_missing_profile(self, cli: Cli, seeded: Paths) -> None:
        result = cli("profile", "default", "nope")
        assert result.exit_code == 1
        assert read_config(seeded).default_profile is None
