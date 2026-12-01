from pathlib import Path

import pytest

from yyama.core.errors import YyamaError
from yyama.core.paths import (
    HOME_ENV_VAR,
    ensure_dirs,
    get_paths,
    load_paths,
    resolve_home,
    to_record_path,
)


class TestResolveHome:
    def test_uses_dot_yyama_in_the_home_folder_by_default(self) -> None:
        assert resolve_home({}) == Path.home() / ".yyama"

    def test_uses_the_environment_variable(self, tmp_path: Path) -> None:
        assert resolve_home({HOME_ENV_VAR: str(tmp_path / "data")}) == (tmp_path / "data")

    def test_makes_a_relative_value_absolute(self) -> None:
        assert resolve_home({HOME_ENV_VAR: "some/dir"}) == (Path.cwd() / "some/dir").resolve()

    def test_ignores_an_empty_value(self) -> None:
        assert resolve_home({HOME_ENV_VAR: "  "}) == Path.home() / ".yyama"

    def test_reads_the_process_environment(self, yyama_home: Path) -> None:
        assert resolve_home() == yyama_home.resolve()


class TestGetPaths:
    def test_puts_every_location_under_the_data_folder(self) -> None:
        data = Path("/data")
        paths = get_paths(data)
        assert paths.installs_dir == data / "bin"
        assert paths.models_dir == data / "models"
        assert paths.profiles_dir == data / "profiles"
        assert paths.logs_dir == data / "logs"
        assert paths.config_file == data / "config.toml"
        assert paths.installs_file == data / "installs.json"
        assert paths.models_file == data / "models.json"
        assert paths.state_file == data / "state.json"
        assert paths.install_dir("b1-cpu") == data / "bin" / "b1-cpu"
        assert paths.profile_file("fast") == data / "profiles" / "fast.toml"
        assert paths.log_file("fast") == data / "logs" / "fast.log"
        assert paths.old_log_file("fast") == data / "logs" / "fast.log.1"

    def test_moves_only_the_installs_and_models_folders(self) -> None:
        paths = get_paths(Path("/data"), installs_dir=Path("/llama"), models_dir=Path("/gguf"))
        assert paths.installs_dir == Path("/llama")
        assert paths.install_dir("b1-cpu") == Path("/llama/b1-cpu")
        assert paths.models_dir == Path("/gguf")
        assert paths.models_file == Path("/data/models.json")
        assert paths.profiles_dir == Path("/data/profiles")

    def test_uses_the_environment_when_no_folder_is_given(self, yyama_home: Path) -> None:
        assert get_paths().home == yyama_home.resolve()

    @pytest.mark.parametrize("name", ["../x", "a/b", "", "a b"])
    def test_refuses_a_name_that_would_leave_its_folder(self, name: str) -> None:
        paths = get_paths(Path("/data"))
        for build in (paths.install_dir, paths.profile_file, paths.log_file, paths.old_log_file):
            with pytest.raises(YyamaError):
                build(name)

    def test_resolves_record_paths(self) -> None:
        paths = get_paths(Path("/data"))
        assert paths.model_path("user/repo/m.gguf") == Path("/data/models/user/repo/m.gguf")
        assert paths.install_path("b1-cpu", "build/bin/llama-server") == Path(
            "/data/bin/b1-cpu/build/bin/llama-server"
        )


class TestToRecordPath:
    def test_is_relative_with_forward_slashes(self, tmp_path: Path) -> None:
        assert to_record_path(tmp_path, tmp_path / "user" / "repo" / "m.gguf") == "user/repo/m.gguf"

    def test_refuses_a_path_outside_the_folder(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not in the subpath"):
            to_record_path(tmp_path / "models", tmp_path / "other" / "m.gguf")


class TestLoadPaths:
    def test_uses_the_defaults_without_a_config_file(self, yyama_home: Path) -> None:
        assert load_paths(yyama_home) == get_paths(yyama_home)

    def test_applies_the_folder_settings(self, yyama_home: Path, tmp_path: Path) -> None:
        yyama_home.mkdir()
        models = tmp_path / "Models"
        (yyama_home / "config.toml").write_text(f"models_dir = '{models}'\n", encoding="utf-8")
        paths = load_paths(yyama_home)
        assert paths.models_dir == models
        assert paths.installs_dir == yyama_home / "bin"
        assert paths.models_file == yyama_home / "models.json"

    def test_reports_a_config_file_that_is_not_valid(self, yyama_home: Path) -> None:
        yyama_home.mkdir()
        (yyama_home / "config.toml").write_text("models_dir = 'relative'\n", encoding="utf-8")
        with pytest.raises(YyamaError, match="not an absolute path"):
            load_paths(yyama_home)


class TestEnsureDirs:
    def test_creates_the_tree_and_can_run_twice(self, tmp_path: Path) -> None:
        paths = get_paths(tmp_path / "nested")
        ensure_dirs(paths)
        ensure_dirs(paths)
        for folder in (paths.installs_dir, paths.models_dir, paths.profiles_dir, paths.logs_dir):
            assert folder.is_dir()
