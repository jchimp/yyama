"""Tests of the `files` commands."""

import json
from collections.abc import Callable
from datetime import UTC, datetime

from tests.files.gguf_files import add_file
from tests.support import CliResult, PromptAnswers
from yyama.core.paths import Paths
from yyama.core.schemas import ModelSource, Profile, RunningServer
from yyama.core.store import open_stores, write_profile
from yyama.files.records import list_models, register_file

type Cli = Callable[..., CliResult]


def test_files_lists_a_table_and_scans_first(paths: Paths, cli: Cli) -> None:
    add_file(paths, "user/repo/Smol-Q4_K_M.gguf")
    add_file(paths, "hand.gguf")
    register_file(
        paths,
        "user/repo/Smol-Q4_K_M.gguf",
        source=ModelSource(repo="user/repo", quant="Q4_K_M", filename="Smol-Q4_K_M.gguf"),
    )

    result = cli("files")

    assert result.exit_code == 0
    for text in ("smol-q4_k_m", "hand", "user/repo", "local", "4096", "llama", "ok", " B"):
        assert text in result.stdout
    assert "Added 'hand' for the new file hand.gguf." in result.stderr


def test_files_says_so_when_there_are_none(paths: Paths, cli: Cli) -> None:
    result = cli("files")

    assert result.exit_code == 0
    assert f"No GGUF files in {paths.models_dir}." in result.stdout


def test_files_json_is_only_json_and_shows_a_missing_file(paths: Paths, cli: Cli) -> None:
    add_file(paths, "a.gguf")
    gone = add_file(paths, "b.gguf")
    register_file(paths, "b.gguf")
    gone.unlink()

    result = cli("files", "--json")

    rows = json.loads(result.stdout)
    assert [(r["alias"], r["status"]) for r in rows] == [("a", "ok"), ("b", "file missing")]
    assert rows[0]["context_length"] == 4096
    assert rows[0]["path"] == str(paths.model_path("a.gguf"))
    assert cli("files", "list", "--json").stdout == result.stdout


def test_show_prints_the_details(paths: Paths, cli: Cli) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="smol")

    result = cli("files", "show", "smol")

    assert result.exit_code == 0
    for text in ("Alias:", "smol", "Q4_K_M", "4096", "Test Model", "llama", "local file"):
        assert text in result.stdout


def test_show_of_a_missing_file_fails_and_names_the_path_and_rm(paths: Paths, cli: Cli) -> None:
    gone = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf")
    gone.unlink()

    result = cli("files", "show", "a")

    assert result.exit_code == 1
    assert str(gone) in result.stderr
    assert "yyama files rm a" in result.stderr


def test_show_of_an_unknown_alias_fails(cli: Cli) -> None:
    result = cli("files", "show", "nope")

    assert result.exit_code == 1
    assert "no local file 'nope'" in result.stderr


def test_rename_changes_the_alias(paths: Paths, cli: Cli) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="old")

    result = cli("files", "rename", "old", "new")

    assert result.exit_code == 0
    assert "Renamed 'old' to 'new'." in result.stdout
    assert [e.model.alias for e in list_models(paths)] == ["new"]


def test_rename_to_a_bad_alias_fails(paths: Paths, cli: Cli) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="old")

    result = cli("files", "rename", "old", "bad name")

    assert result.exit_code == 1
    assert "not a valid alias" in result.stderr


def test_rename_warns_about_a_profile_and_a_server_that_name_the_old_alias(
    paths: Paths, cli: Cli
) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="old")
    write_profile(paths, Profile(name="fast", model="old"))
    server = RunningServer(
        name="fast",
        model="old",
        install="b1-cpu",
        pid=77,
        host="127.0.0.1",
        port=8080,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    open_stores(paths).state.update(lambda s: s.model_copy(update={"servers": [server]}))

    result = cli("files", "rename", "old", "new")

    assert result.exit_code == 0
    assert "profile 'fast' (model) still names 'old'" in result.stderr
    assert "server 'fast' (model, PID 77) still names 'old'" in result.stderr
    assert "Profiles were not changed" in result.stderr


def test_rm_dry_run_deletes_nothing(paths: Paths, cli: Cli) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")

    result = cli("files", "rm", "a", "--dry-run")

    assert result.exit_code == 0
    assert str(file) in result.stdout
    assert "Dry run: nothing was changed." in result.stdout
    assert file.exists()
    assert len(list_models(paths)) == 1


def test_rm_asks_and_does_nothing_on_no(
    paths: Paths, cli: Cli, answer_prompts: PromptAnswers
) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")
    answer_prompts.reply = False

    result = cli("files", "rm", "a")

    assert result.exit_code == 1
    assert "Not confirmed" in result.stderr
    assert answer_prompts.questions == ["Delete these files and the record 'a'?"]
    assert file.exists()


def test_rm_deletes_after_yes(paths: Paths, cli: Cli, answer_prompts: PromptAnswers) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")

    result = cli("files", "rm", "a")

    assert result.exit_code == 0
    assert "Deleted 'a'." in result.stdout
    assert answer_prompts.questions
    assert not file.exists()
    assert list_models(paths) == []


def test_rm_with_yes_asks_nothing(paths: Paths, cli: Cli) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")

    result = cli("files", "rm", "a", "--yes")

    assert result.exit_code == 0
    assert not file.exists()


def test_rm_without_a_terminal_and_without_yes_fails_and_keeps_the_file(
    paths: Paths, cli: Cli
) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")

    result = cli("files", "rm", "a")

    assert result.exit_code == 1
    assert "--yes" in result.stderr
    assert file.exists()


def test_rm_of_a_record_whose_file_is_missing_removes_the_record(paths: Paths, cli: Cli) -> None:
    gone = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")
    gone.unlink()

    result = cli("files", "rm", "a", "--yes")

    assert result.exit_code == 0
    assert "is not on the disk" in result.stdout
    assert list_models(paths) == []


def test_rm_refuses_a_file_that_a_profile_uses_also_in_a_dry_run(paths: Paths, cli: Cli) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")
    write_profile(paths, Profile(name="fast", model="a"))

    for flags in (["--yes"], ["--dry-run"]):
        result = cli("files", "rm", "a", *flags)

        assert result.exit_code == 1
        assert "profile 'fast' (model)" in result.stderr
    assert file.exists()


def test_rm_of_an_unknown_alias_fails(cli: Cli) -> None:
    result = cli("files", "rm", "nope", "--yes")

    assert result.exit_code == 1
    assert "no local file 'nope'" in result.stderr
