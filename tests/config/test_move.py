"""The move of the files of the records to a new folder (`yyama.config.move`)."""

import dataclasses
import threading
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support import CliResult
from yyama.config.move import (
    TEMP_SUFFIX,
    MoveCancelledError,
    MovePlan,
    MoveProgress,
    check_move,
    describe_plan,
    execute_move,
    plan_move,
)
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths, load_paths
from yyama.core.schemas import Install, ModelFile, RunningServer
from yyama.core.store import open_stores
from yyama.files.records import list_models

type Cli = Callable[..., CliResult]

NOW = datetime(2026, 12, 6, tzinfo=UTC)


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The current folder of the commands, outside the data folder."""
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def no_servers() -> list[RunningServer]:
    return []


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def add_models(paths: Paths, files: dict[str, str]) -> None:
    """Add one record per alias. `files` maps the alias to the record path."""
    records = [
        ModelFile(alias=alias, file=file, size_bytes=1, added_at=NOW)
        for alias, file in files.items()
    ]
    open_stores(paths).models.update(lambda current: current.model_copy(update={"models": records}))


def add_installs(paths: Paths, *ids: str) -> None:
    installs = [
        Install(id=item, tag="b1", backend="cpu", server_path="llama-server", installed_at=NOW)
        for item in ids
    ]
    open_stores(paths).installs.update(
        lambda current: current.model_copy(update={"installs": installs})
    )


def three_models(paths: Paths) -> None:
    """`a` in a subfolder, `b` in two parts, and a file that no record names."""
    write(paths.models_dir / "user" / "repo" / "a.gguf", b"aaaa")
    write(paths.models_dir / "b-00001-of-00002.gguf", b"bb")
    write(paths.models_dir / "b-00002-of-00002.gguf", b"bbb")
    write(paths.models_dir / "notes.txt", b"mine")
    add_models(paths, {"a": "user/repo/a.gguf", "b": "b-00001-of-00002.gguf"})


def plan_models(paths: Paths, target: Path, *, copy: bool = False) -> MovePlan:
    plan = plan_move(
        paths.home, "models_dir", str(target), target.parent, running_servers=no_servers
    )
    # The test folders are on one drive. A copy is what another drive needs.
    return dataclasses.replace(plan, same_drive=False) if copy else plan


def config_of(paths: Paths) -> dict[str, object]:
    if not paths.config_file.exists():
        return {}
    return tomllib.loads(paths.config_file.read_text(encoding="utf-8"))


class TestPlan:
    def test_lists_the_files_of_the_records_with_all_parts(self, paths: Paths, work: Path) -> None:
        three_models(paths)
        add_models(
            paths,
            {"a": "user/repo/a.gguf", "b": "b-00001-of-00002.gguf", "gone": "gone.gguf"},
        )
        plan = plan_models(paths, work / "new")
        assert [(item.relative, item.state, item.size_bytes) for item in plan.items] == [
            ("b-00001-of-00002.gguf", "move", 2),
            ("b-00002-of-00002.gguf", "move", 3),
            ("user/repo/a.gguf", "move", 4),
        ]
        assert plan.bytes_to_move == 9
        assert plan.missing_records == 1
        assert plan.other_files == 1
        assert plan.same_drive
        assert not plan.to_default
        assert describe_plan(plan) == [
            f"Move 3 GGUF files (9 B) from {paths.models_dir.resolve()} to "
            f"{(work / 'new').resolve()}.",
            "1 records have no file in the old folder: nothing moves for them.",
            "1 other files in the old folder are not in the records and stay there.",
        ]

    def test_a_file_in_the_new_folder_is_present_or_a_conflict(
        self, paths: Paths, work: Path
    ) -> None:
        three_models(paths)
        write(work / "new" / "user" / "repo" / "a.gguf", b"AAAA")
        write(work / "new" / "b-00001-of-00002.gguf", b"other size")
        plan = plan_models(paths, work / "new")
        assert {item.relative: item.state for item in plan.items} == {
            "b-00001-of-00002.gguf": "conflict",
            "b-00002-of-00002.gguf": "move",
            "user/repo/a.gguf": "present",
        }
        with pytest.raises(YyamaError, match=r"1 files exist in .* already and are different"):
            check_move(plan)

    def test_a_dry_run_plan_does_not_create_the_folder(self, paths: Paths, work: Path) -> None:
        three_models(paths)
        plan = plan_move(
            paths.home, "models_dir", "new", work, create=False, running_servers=no_servers
        )
        assert plan.target_dir == (work / "new").resolve()
        assert not (work / "new").exists()

    def test_refuses_the_same_folder_and_a_folder_inside_the_old_one(
        self, paths: Paths, work: Path
    ) -> None:
        three_models(paths)
        with pytest.raises(YyamaError, match="is the models_dir folder already"):
            plan_models(paths, paths.models_dir)
        with pytest.raises(YyamaError, match="inside each other"):
            plan_models(paths, paths.models_dir / "user" / "deeper")

    def test_a_running_server_that_uses_a_file_blocks(self, paths: Paths, work: Path) -> None:
        three_models(paths)
        server = RunningServer(
            name="fast",
            model="a",
            install="b1-cpu",
            pid=42,
            host="127.0.0.1",
            port=8080,
            started_at=NOW,
        )
        other = server.model_copy(update={"name": "else", "model": "not-here"})
        plan = plan_move(
            paths.home, "models_dir", "new", work, running_servers=lambda: [server, other]
        )
        assert [item.name for item in plan.blocking_servers] == ["fast"]
        with pytest.raises(YyamaError, match=r"Running servers use files.*'fast' \(PID 42\)"):
            check_move(plan)
        with pytest.raises(YyamaError, match="Running servers"):
            execute_move(paths.home, plan)
        assert (paths.models_dir / "user" / "repo" / "a.gguf").is_file()

    def test_too_little_free_space_is_refused_before_a_copy(self, paths: Paths, work: Path) -> None:
        three_models(paths)
        plan = plan_models(paths, work / "new", copy=True)
        with pytest.raises(YyamaError, match=r"has 8 B free, and the files need 9 B"):
            execute_move(paths.home, plan, free_bytes=lambda folder: 8)
        assert list((work / "new").iterdir()) == []
        # A rename needs no space.
        check_move(dataclasses.replace(plan, same_drive=True), free_bytes=lambda folder: 0)


@pytest.mark.parametrize("copy", [True, False], ids=["copy", "rename"])
class TestMoveModels:
    def test_moves_the_files_and_sets_the_folder(
        self, paths: Paths, work: Path, copy: bool
    ) -> None:
        three_models(paths)
        old = paths.models_dir
        target = work / "new"
        reports: list[MoveProgress] = []

        result = execute_move(
            paths.home, plan_models(paths, target, copy=copy), on_progress=reports.append
        )

        assert (target / "user" / "repo" / "a.gguf").read_bytes() == b"aaaa"
        assert (target / "b-00001-of-00002.gguf").read_bytes() == b"bb"
        assert (target / "b-00002-of-00002.gguf").read_bytes() == b"bbb"
        # The old folder keeps only the file that no record names; empty folders are gone.
        assert sorted(path.name for path in old.rglob("*")) == ["notes.txt"]
        assert config_of(paths) == {"models_dir": str(target.resolve())}
        assert result.moved == 3
        assert result.moved_bytes == 9
        assert result.already_present == 0
        assert result.not_deleted == ()
        assert result.change.missing == 0
        assert reports[-1].done_bytes == reports[-1].total_bytes == 9
        assert reports[-1].file_count == 3
        # The records did not change, and they find their files.
        assert [entry.status for entry in list_models(load_paths(paths.home))] == ["ok", "ok"]

    def test_merges_with_files_that_are_there_already(
        self, paths: Paths, work: Path, copy: bool
    ) -> None:
        three_models(paths)
        target = work / "new"
        # Same size: it counts as moved, and is not written again.
        write(target / "user" / "repo" / "a.gguf", b"KEPT")
        write(target / "theirs.gguf", b"t")

        result = execute_move(paths.home, plan_models(paths, target, copy=copy))

        assert (target / "user" / "repo" / "a.gguf").read_bytes() == b"KEPT"
        assert (target / "theirs.gguf").is_file()
        assert not (paths.models_dir / "user").exists()
        assert result.moved == 2
        assert result.already_present == 1

    def test_a_conflict_moves_nothing(self, paths: Paths, work: Path, copy: bool) -> None:
        three_models(paths)
        target = work / "new"
        write(target / "user" / "repo" / "a.gguf", b"another model")
        with pytest.raises(YyamaError, match="Nothing was moved"):
            execute_move(paths.home, plan_models(paths, target, copy=copy))
        assert (paths.models_dir / "b-00001-of-00002.gguf").is_file()
        assert not (target / "b-00001-of-00002.gguf").exists()
        assert config_of(paths) == {}

    def test_a_failure_keeps_the_setting_and_the_originals(
        self, paths: Paths, work: Path, copy: bool
    ) -> None:
        three_models(paths)
        target = work / "new"
        # `user` is a file in the new folder: the folder `user/repo` cannot be made.
        write(target / "user", b"")
        with pytest.raises(YyamaError, match="Cannot move"):
            execute_move(paths.home, plan_models(paths, target, copy=copy))
        assert config_of(paths) == {}
        for name in ("b-00001-of-00002.gguf", "b-00002-of-00002.gguf", "user/repo/a.gguf"):
            assert (paths.models_dir / name).is_file()
        # A rename is undone. A copy stays, so that the next run does not copy it again.
        assert (target / "b-00001-of-00002.gguf").exists() is copy


class TestCancel:
    def test_a_cancel_keeps_the_setting_and_the_next_run_continues(
        self, paths: Paths, work: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("yyama.config.move.COPY_CHUNK_BYTES", 1)
        three_models(paths)
        target = work / "new"
        cancel = threading.Event()

        def stop_in_the_second_file(report: MoveProgress) -> None:
            if report.file_index == 2 and report.done_bytes == 3:
                cancel.set()

        with pytest.raises(MoveCancelledError):
            execute_move(
                paths.home,
                plan_models(paths, target, copy=True),
                on_progress=stop_in_the_second_file,
                cancel=cancel,
            )

        assert config_of(paths) == {}
        assert (paths.models_dir / "b-00001-of-00002.gguf").read_bytes() == b"bb"
        assert (paths.models_dir / "b-00002-of-00002.gguf").read_bytes() == b"bbb"
        # The complete copy stays; the file in work is removed.
        assert sorted(path.name for path in target.iterdir()) == ["b-00001-of-00002.gguf"]
        assert not list(target.rglob(f"*{TEMP_SUFFIX}"))

        again = plan_models(paths, target, copy=True)
        assert [item.state for item in again.items] == ["present", "move", "move"]
        result = execute_move(paths.home, again)
        assert result.moved == 2
        assert result.already_present == 1
        assert not (paths.models_dir / "b-00001-of-00002.gguf").exists()
        assert config_of(paths) == {"models_dir": str(target.resolve())}


class TestMoveInstalls:
    @pytest.mark.parametrize("copy", [True, False], ids=["copy", "rename"])
    def test_moves_the_folder_of_each_install(self, paths: Paths, work: Path, copy: bool) -> None:
        write(paths.installs_dir / "b1-cpu" / "llama-server", b"program")
        write(paths.installs_dir / "b1-cpu" / "lib" / "libllama.so", b"library")
        write(paths.installs_dir / "not-an-install" / "file", b"x")
        add_installs(paths, "b1-cpu", "b2-cuda")
        target = work / "llama"

        plan = plan_move(paths.home, "installs_dir", str(target), work, running_servers=no_servers)
        assert [item.relative for item in plan.items] == [
            "b1-cpu/lib/libllama.so",
            "b1-cpu/llama-server",
        ]
        assert plan.missing_records == 1
        assert plan.other_files == 1
        result = execute_move(
            paths.home, dataclasses.replace(plan, same_drive=False) if copy else plan
        )

        assert (target / "b1-cpu" / "llama-server").read_bytes() == b"program"
        assert (target / "b1-cpu" / "lib" / "libllama.so").read_bytes() == b"library"
        assert not (paths.installs_dir / "b1-cpu").exists()
        assert (paths.installs_dir / "not-an-install" / "file").is_file()
        assert config_of(paths) == {"installs_dir": str(target.resolve())}
        # `b2-cuda` had no folder before the move either.
        assert (result.change.missing, result.change.total) == (1, 2)

    def test_a_server_of_an_install_blocks(self, paths: Paths, work: Path) -> None:
        write(paths.installs_dir / "b1-cpu" / "llama-server", b"program")
        add_installs(paths, "b1-cpu")
        server = RunningServer(
            name="fast",
            model="a",
            install="b1-cpu",
            pid=42,
            host="127.0.0.1",
            port=8080,
            started_at=NOW,
        )
        plan = plan_move(
            paths.home, "installs_dir", "llama", work, running_servers=lambda: [server]
        )
        with pytest.raises(YyamaError, match="Running servers"):
            check_move(plan)


class TestCommand:
    def test_set_with_move_moves_and_reports(self, cli: Cli, paths: Paths, work: Path) -> None:
        three_models(paths)
        target = (work / "new").resolve()

        result = cli("config", "set", "models_dir", "new", "--move", "--yes")

        assert result.exit_code == 0, result.stderr
        assert result.stdout.splitlines() == [
            f"Move 3 GGUF files (9 B) from {paths.models_dir.resolve()} to {target}.",
            "1 other files in the old folder are not in the records and stay there.",
            f"models_dir is now {target}.",
            "3 files moved (9 B).",
        ]
        assert (target / "user" / "repo" / "a.gguf").is_file()
        assert not (paths.models_dir / "user").exists()

    def test_unset_with_move_goes_back_to_the_default_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        three_models(paths)
        assert cli("config", "set", "models_dir", "new", "--move", "--yes").exit_code == 0

        result = cli("config", "unset", "models_dir", "--move", "--yes")

        assert result.exit_code == 0, result.stderr
        assert f"models_dir is now {paths.models_dir.resolve()} (default)." in result.stdout
        assert (paths.models_dir / "user" / "repo" / "a.gguf").is_file()
        assert "models_dir" not in config_of(paths)
        assert not (work / "new" / "user").exists()

    def test_a_dry_run_shows_the_plan_and_changes_nothing(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        three_models(paths)
        result = cli("config", "set", "models_dir", "new", "--move", "--dry-run")
        assert result.exit_code == 0, result.stderr
        assert result.stdout.splitlines()[0].startswith("Move 3 GGUF files (9 B) from ")
        assert result.stdout.splitlines()[-1] == "Dry run: nothing was changed."
        assert not (work / "new").exists()
        assert (paths.models_dir / "user" / "repo" / "a.gguf").is_file()
        assert config_of(paths) == {}

    def test_no_to_the_question_changes_nothing(self, cli: Cli, paths: Paths, work: Path) -> None:
        three_models(paths)
        result = cli("config", "set", "models_dir", "new", "--move", input="n\n")
        assert result.exit_code != 0
        assert (paths.models_dir / "user" / "repo" / "a.gguf").is_file()
        assert config_of(paths) == {}

    def test_a_conflict_is_refused_before_the_question(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        three_models(paths)
        write(work / "new" / "user" / "repo" / "a.gguf", b"another model")
        result = cli("config", "set", "models_dir", "new", "--move")
        assert result.exit_code == 1
        assert "user/repo/a.gguf" in result.stderr
        assert "Nothing was moved." in result.stderr

    def test_move_is_only_for_the_folder_settings(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "set", "theme", "light", "--move")
        assert result.exit_code == 1
        assert result.stderr == (
            "Error: --move is not for 'theme'.\nUse it with installs_dir or models_dir.\n"
        )
        assert config_of(paths) == {}

    def test_yes_and_dry_run_need_move(self, cli: Cli, paths: Paths, work: Path) -> None:
        for option in ("--yes", "--dry-run"):
            result = cli("config", "set", "models_dir", "new", option)
            assert result.exit_code == 1
            assert "--yes and --dry-run are only for a move." in result.stderr
        assert config_of(paths) == {}
        assert not (work / "new").exists()
