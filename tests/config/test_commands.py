import json
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support import CliResult
from yyama.core.paths import Paths, load_paths
from yyama.core.schemas import Install, ModelFile, Profile
from yyama.core.store import open_stores, write_profile

type Cli = Callable[..., CliResult]

NOW = datetime(2026, 11, 27, tzinfo=UTC)


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The current folder of the commands, outside the data folder."""
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def read_config_file(paths: Paths) -> dict[str, object]:
    return tomllib.loads(paths.config_file.read_text(encoding="utf-8"))


class TestGet:
    def test_shows_the_defaults(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "get")
        assert result.exit_code == 0
        assert result.stdout.splitlines() == [
            f"installs_dir      {paths.home / 'bin'}  (default)",
            f"models_dir        {paths.home / 'models'}  (default)",
            "theme             dark  (default)",
            "dashboard_layout  classic  (default)",
            "default_install   (not set)",
            "default_profile   (not set)",
            "port_range_start  8080  (default)",
        ]
        # A read creates nothing.
        assert not paths.home.exists()

    def test_shows_one_value_for_a_script(self, cli: Cli, paths: Paths) -> None:
        assert cli("config", "get", "models_dir").stdout == f"{paths.home / 'models'}\n"
        assert cli("config", "get", "default_profile").stdout == "\n"

    def test_prints_json(self, cli: Cli, paths: Paths) -> None:
        rows = json.loads(cli("config", "get", "--json").stdout)
        assert rows[0] == {
            "key": "installs_dir",
            "value": str(paths.home / "bin"),
            "is_default": True,
        }
        assert rows[3] == {"key": "dashboard_layout", "value": "classic", "is_default": True}
        assert rows[4] == {"key": "default_install", "value": None, "is_default": True}
        one = json.loads(cli("config", "get", "theme", "--json").stdout)
        assert one == {"key": "theme", "value": "dark", "is_default": True}

    def test_refuses_an_unknown_key(self, cli: Cli) -> None:
        result = cli("config", "get", "colour")
        assert result.exit_code == 1
        assert result.stderr.startswith(
            "Error: Unknown setting 'colour'.\nUse one of: installs_dir"
        )

    def test_reports_a_config_file_that_is_not_valid(self, cli: Cli, paths: Paths) -> None:
        paths.home.mkdir(parents=True)
        paths.config_file.write_text("theme = 'pink'\n", encoding="utf-8")
        result = cli("config", "get")
        assert result.exit_code == 1
        assert "config.toml is not valid: theme:" in result.stderr


class TestTheme:
    def test_sets_shows_and_unsets(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "set", "theme", "light")
        assert result.exit_code == 0
        assert result.stdout == "theme is now light.\n"
        assert read_config_file(paths) == {"theme": "light"}
        assert cli("config", "get", "theme").stdout == "light\n"

        result = cli("config", "unset", "theme")
        assert result.stdout == "theme is now dark (default).\n"
        assert read_config_file(paths) == {}

    def test_refuses_an_unknown_theme(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "set", "theme", "solarized")
        assert result.exit_code == 1
        assert result.stderr == "Error: Unknown theme 'solarized'.\nUse one of: dark, light.\n"
        assert not paths.config_file.exists()


class TestDashboardLayout:
    def test_sets_shows_and_unsets(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "set", "dashboard_layout", "log")
        assert result.exit_code == 0
        assert result.stdout == "dashboard_layout is now log.\n"
        assert read_config_file(paths) == {"dashboard_layout": "log"}
        assert cli("config", "get", "dashboard_layout").stdout == "log\n"

        result = cli("config", "unset", "dashboard_layout")
        assert result.stdout == "dashboard_layout is now classic (default).\n"
        assert read_config_file(paths) == {}

    def test_refuses_an_unknown_layout(self, cli: Cli, paths: Paths) -> None:
        result = cli("config", "set", "dashboard_layout", "grid")
        assert result.exit_code == 1
        assert result.stderr == (
            "Error: Unknown Dashboard layout 'grid'.\nUse one of: classic, log, charts.\n"
        )
        assert not paths.config_file.exists()

    def test_refuses_an_unknown_layout_in_the_file(self, cli: Cli, paths: Paths) -> None:
        paths.home.mkdir(parents=True, exist_ok=True)
        paths.config_file.write_text("dashboard_layout = 'grid'\n", encoding="utf-8")
        result = cli("config", "get")
        assert result.exit_code == 1
        assert "config.toml is not valid: dashboard_layout:" in result.stderr


class TestFolders:
    def test_set_stores_an_absolute_folder_and_creates_it(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        models = work.parent / "Models"
        result = cli("config", "set", "models_dir", str(models))
        assert result.exit_code == 0, result.stderr
        assert result.stdout == f"models_dir is now {models.resolve()}.\nNo files were moved.\n"
        assert result.stderr == ""
        assert models.is_dir()
        # The write test leaves nothing behind.
        assert list(models.iterdir()) == []
        loaded = load_paths(paths.home)
        assert loaded.models_dir == models.resolve()
        assert loaded.installs_dir == paths.home / "bin"
        assert loaded.models_file == paths.home / "models.json"
        assert cli("config", "get", "models_dir").stdout == f"{models.resolve()}\n"

    def test_set_resolves_a_relative_folder_from_the_current_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        assert cli("config", "set", "installs_dir", "llama.cpp").exit_code == 0
        assert load_paths(paths.home).installs_dir == (work / "llama.cpp").resolve()

    def test_set_warns_about_records_not_in_the_new_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        open_stores(paths).models.update(
            lambda current: current.model_copy(
                update={
                    "models": [
                        ModelFile(alias="a", file="user/a.gguf", size_bytes=0, added_at=NOW),
                        ModelFile(alias="b", file="b.gguf", size_bytes=0, added_at=NOW),
                    ]
                }
            )
        )
        models = work / "Models"
        models.mkdir()
        (models / "b.gguf").write_bytes(b"")

        result = cli("config", "set", "models_dir", str(models))

        assert result.exit_code == 0
        assert result.stderr == (
            f"Warning: 1 of 2 GGUF file records point to a file or folder that is not in "
            f"{models.resolve()}. Copy the files there with the same subfolders, or set the "
            "folder back.\n"
        )

    def test_set_warns_about_installs_not_in_the_new_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        install = Install(
            id="b1-cpu", tag="b1", backend="cpu", server_path="llama-server", installed_at=NOW
        )
        open_stores(paths).installs.update(
            lambda current: current.model_copy(update={"installs": [install]})
        )
        result = cli("config", "set", "installs_dir", str(work / "llama"))
        assert "Warning: 1 of 1 install records" in result.stderr

    def test_unset_goes_back_to_the_default_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        cli("config", "set", "models_dir", str(work / "Models"))
        result = cli("config", "unset", "models_dir")
        default = (paths.home / "models").resolve()
        assert result.stdout == f"models_dir is now {default} (default).\nNo files were moved.\n"
        assert "models_dir" not in read_config_file(paths)

    def test_refuses_the_data_folder_or_a_folder_above_it(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        for folder in (paths.home, paths.home.parent):
            result = cli("config", "set", "models_dir", str(folder))
            assert result.exit_code == 1
            assert "data folder" in result.stderr
        assert not paths.config_file.exists()

    def test_accepts_a_folder_inside_the_data_folder(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        assert cli("config", "set", "models_dir", str(paths.home / "gguf")).exit_code == 0

    def test_refuses_a_folder_that_overlaps_the_other_setting(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        shared = work / "shared"
        assert cli("config", "set", "installs_dir", str(shared)).exit_code == 0
        for folder in (shared, shared / "models", work):
            result = cli("config", "set", "models_dir", str(folder))
            assert result.exit_code == 1
            assert "overlaps the installs_dir folder" in result.stderr

    def test_refuses_to_go_back_to_a_default_that_the_other_setting_uses(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        cli("config", "set", "models_dir", str(work / "Models"))
        cli("config", "set", "installs_dir", str(paths.home / "models"))
        result = cli("config", "unset", "models_dir")
        assert result.exit_code == 1
        assert "overlaps" in result.stderr

    def test_refuses_a_folder_that_cannot_be_created(
        self, cli: Cli, paths: Paths, work: Path
    ) -> None:
        blocker = work / "file.txt"
        blocker.write_text("", encoding="utf-8")
        result = cli("config", "set", "models_dir", str(blocker / "sub"))
        assert result.exit_code == 1
        assert "Cannot create the folder" in result.stderr


class TestDefaults:
    def test_sets_and_unsets_the_default_profile(self, cli: Cli, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol"))
        result = cli("config", "set", "default_profile", "fast")
        assert result.stdout == "default_profile is now fast.\n"
        assert read_config_file(paths) == {"default_profile": "fast"}
        result = cli("config", "unset", "default_profile")
        assert result.stdout == "default_profile is now (not set) (default).\n"

    def test_refuses_a_profile_that_does_not_exist(self, cli: Cli) -> None:
        result = cli("config", "set", "default_profile", "fast")
        assert result.exit_code == 1
        assert result.stderr == (
            "Error: There is no profile 'fast'.\nUse `yyama list` to see the profiles.\n"
        )

    def test_refuses_a_name_that_breaks_the_rule(self, cli: Cli) -> None:
        result = cli("config", "set", "default_profile", "../x")
        assert result.exit_code == 1
        assert "not a valid profile name" in result.stderr

    def test_sets_the_default_install(self, cli: Cli, paths: Paths) -> None:
        install = Install(
            id="b1-cpu", tag="b1", backend="cpu", server_path="llama-server", installed_at=NOW
        )
        open_stores(paths).installs.update(
            lambda current: current.model_copy(update={"installs": [install]})
        )
        assert cli("config", "set", "default_install", "b1-cpu").exit_code == 0
        assert read_config_file(paths) == {"default_install": "b1-cpu"}

    def test_refuses_an_install_that_does_not_exist(self, cli: Cli) -> None:
        result = cli("config", "set", "default_install", "b1-cpu")
        assert result.exit_code == 1
        assert "There is no install 'b1-cpu'" in result.stderr
        assert "yyama llama list" in result.stderr


class TestPortRangeStart:
    def test_sets_and_unsets(self, cli: Cli, paths: Paths) -> None:
        assert cli("config", "set", "port_range_start", "9000").stdout == (
            "port_range_start is now 9000.\n"
        )
        assert read_config_file(paths) == {"port_range_start": 9000}
        assert cli("config", "unset", "port_range_start").stdout == (
            "port_range_start is now 8080 (default).\n"
        )
        assert read_config_file(paths) == {}

    @pytest.mark.parametrize("value", ["0", "65536", "80a", "-1", "8e3", ""])
    def test_refuses_a_value_that_is_not_a_port(self, cli: Cli, value: str) -> None:
        # "--": a value that starts with "-" is an option otherwise.
        result = cli("config", "set", "port_range_start", "--", value)
        assert result.exit_code == 1
        assert "is not a port number" in result.stderr


def test_set_refuses_an_unknown_key(cli: Cli) -> None:
    result = cli("config", "set", "colour", "x")
    assert result.exit_code == 1
    assert "Unknown setting 'colour'" in result.stderr


def test_no_subcommand_shows_the_help(cli: Cli) -> None:
    result = cli("config")
    assert "get" in result.stdout + result.stderr
