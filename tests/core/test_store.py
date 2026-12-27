import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from filelock import FileLock
from pydantic import BaseModel

from yyama.core import store as store_module
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import Config, Install, ModelFile, Profile, RunningServer
from yyama.core.store import (
    JsonStore,
    delete_profile_file,
    list_profile_names,
    open_stores,
    profile_exists,
    read_config,
    read_profile,
    read_toml,
    rename_profile_file,
    update_config,
    write_profile,
    write_text_atomic,
    write_toml,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class Counter(BaseModel):
    count: int = 0


@pytest.fixture
def file(tmp_path: Path) -> Path:
    return tmp_path / "sub" / "counter.json"


def increment(counter: Counter) -> Counter:
    counter.count += 1
    return counter


class TestJsonStore:
    def test_reads_the_defaults_when_the_file_does_not_exist(self, file: Path) -> None:
        assert JsonStore(file, Counter).read() == Counter()
        assert not file.exists()

    def test_update_writes_and_read_reads_back(self, file: Path) -> None:
        store = JsonStore(file, Counter)
        assert store.update(increment) == Counter(count=1)
        assert store.read() == Counter(count=1)
        assert file.read_text(encoding="utf-8") == '{\n  "count": 1\n}\n'

    def test_leaves_no_temp_file_behind(self, file: Path) -> None:
        JsonStore(file, Counter).update(increment)
        assert [item.name for item in file.parent.glob("*.tmp")] == []

    def test_fails_on_a_file_that_is_not_json_and_does_not_replace_it(self, file: Path) -> None:
        store = JsonStore(file, Counter)
        store.update(increment)
        file.write_text("{ broken", encoding="utf-8")
        with pytest.raises(YyamaError, match="is not valid JSON") as caught:
            store.read()
        assert caught.value.hint is not None
        with pytest.raises(YyamaError, match="is not valid JSON"):
            store.update(increment)
        assert file.read_text(encoding="utf-8") == "{ broken"

    def test_fails_on_a_file_with_the_wrong_shape(self, file: Path) -> None:
        file.parent.mkdir(parents=True)
        file.write_text('{"count": "many"}', encoding="utf-8")
        with pytest.raises(YyamaError, match=r"is not valid: count: Input should be"):
            JsonStore(file, Counter).read()

    def test_does_not_write_a_change_that_the_model_refuses(self, file: Path) -> None:
        store = JsonStore(file, Counter)
        store.update(increment)

        def bad(counter: Counter) -> Counter:
            counter.count = "many"  # pyright: ignore[reportAttributeAccessIssue]
            return counter

        with pytest.raises(YyamaError, match=r"The change to .+ is not valid"):
            store.update(bad)
        assert store.read() == Counter(count=1)

    def test_does_not_write_when_the_change_raises(self, file: Path) -> None:
        store = JsonStore(file, Counter)
        store.update(increment)

        def fail(counter: Counter) -> Counter:
            raise YyamaError("stop")

        with pytest.raises(YyamaError, match="stop"):
            store.update(fail)
        assert store.read() == Counter(count=1)
        # The lock was released.
        assert store.update(increment) == Counter(count=2)

    def test_does_not_lose_changes_when_updates_run_at_the_same_time(self, file: Path) -> None:
        # Separate store objects stand in for separate CLI processes.
        # The long time limit: the test is about lost changes, not about speed. With the
        # default of 10 seconds, a thread ran out of time when other test processes did file
        # work at the same moment (a parallel run, or a slow disk).
        def work() -> None:
            for _ in range(5):
                JsonStore(file, Counter, lock_timeout=300).update(increment)

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert JsonStore(file, Counter).read() == Counter(count=40)

    def test_times_out_when_another_command_holds_the_lock(self, file: Path) -> None:
        file.parent.mkdir(parents=True)
        other = FileLock(f"{file}.lock")
        result: list[BaseException] = []

        def try_update() -> None:
            try:
                JsonStore(file, Counter, lock_timeout=0.1).update(increment)
            except BaseException as error:
                result.append(error)

        with other:
            # Another thread: the same thread could take the lock again.
            thread = threading.Thread(target=try_update)
            thread.start()
            thread.join()
        assert len(result) == 1
        assert isinstance(result[0], YyamaError)
        assert "Could not lock" in str(result[0])
        assert not file.exists()

    def test_a_lock_file_that_nobody_holds_does_not_block(self, file: Path) -> None:
        # A command that crashed leaves the lock file; the OS released the lock itself.
        file.parent.mkdir(parents=True)
        Path(f"{file}.lock").write_text("", encoding="utf-8")
        assert JsonStore(file, Counter, lock_timeout=0.5).update(increment) == Counter(count=1)

    def test_refuses_an_update_inside_an_update_of_the_same_file(self, file: Path) -> None:
        store = JsonStore(file, Counter)

        def nested(counter: Counter) -> Counter:
            store.update(increment)
            return counter

        with pytest.raises(RuntimeError, match="inside an update"):
            store.update(nested)
        assert store.read() == Counter()


class TestOpenStores:
    def test_gives_empty_records_for_a_new_data_folder(self, paths: Paths) -> None:
        stores = open_stores(paths)
        assert stores.installs.read().installs == []
        assert stores.models.read().models == []
        assert stores.state.read().servers == []

    def test_round_trips_records(self, paths: Paths) -> None:
        stores = open_stores(paths)
        install = Install(
            id="b1-cpu", tag="b1", backend="cpu", server_path="llama-server", installed_at=NOW
        )
        model = ModelFile(alias="smol", file="u/r/smol.gguf", size_bytes=5, added_at=NOW)

        stores.installs.update(lambda current: current.model_copy(update={"installs": [install]}))
        stores.models.update(lambda current: current.model_copy(update={"models": [model]}))
        assert stores.installs.read().installs == [install]
        assert stores.models.read().models == [model]
        assert paths.installs_file.is_file()
        assert paths.models_file.is_file()


class TestWriteTextAtomic:
    def test_creates_the_folder_and_replaces_the_file(self, tmp_path: Path) -> None:
        target = tmp_path / "a" / "b.txt"
        write_text_atomic(target, "one")
        write_text_atomic(target, "two\n")
        assert target.read_bytes() == b"two\n"
        assert sorted(item.name for item in target.parent.iterdir()) == ["b.txt"]


class TestToml:
    def test_reads_none_for_a_missing_file(self, tmp_path: Path) -> None:
        assert read_toml(tmp_path / "none.toml") is None

    def test_round_trips(self, tmp_path: Path) -> None:
        file = tmp_path / "x.toml"
        write_toml(file, {"a": 1, "t": {"b": "c"}})
        assert read_toml(file) == {"a": 1, "t": {"b": "c"}}

    def test_reports_a_file_that_is_not_toml(self, tmp_path: Path) -> None:
        file = tmp_path / "x.toml"
        file.write_text("a = = 1", encoding="utf-8")
        with pytest.raises(YyamaError, match="is not valid TOML"):
            read_toml(file)


class TestConfigFile:
    def test_reads_the_defaults_without_a_file(self, paths: Paths) -> None:
        assert read_config(paths) == Config()
        assert not paths.config_file.exists()

    def test_writes_only_what_is_set(self, paths: Paths, tmp_path: Path) -> None:
        models = tmp_path / "Models"
        config = update_config(
            paths, lambda current: current.model_copy(update={"models_dir": models})
        )
        assert config.models_dir == models
        text = paths.config_file.read_text(encoding="utf-8")
        assert "models_dir" in text
        assert "port_range_start" not in text
        assert read_config(paths) == config

    def test_does_not_write_settings_that_are_not_valid(self, paths: Paths) -> None:
        with pytest.raises(YyamaError, match="not valid"):
            update_config(paths, lambda current: current.model_copy(update={"theme": "pink"}))
        assert not paths.config_file.exists()

    def test_reports_an_unknown_key(self, paths: Paths) -> None:
        paths.home.mkdir(parents=True)
        paths.config_file.write_text("colour = 'dark'\n", encoding="utf-8")
        with pytest.raises(YyamaError, match="colour: Extra inputs are not permitted"):
            read_config(paths)


class TestProfileFiles:
    def test_lists_nothing_without_a_folder(self, paths: Paths) -> None:
        assert list_profile_names(paths) == []

    def test_writes_reads_and_lists(self, paths: Paths) -> None:
        profile = Profile(
            name="fast",
            model="smol",
            port=8081,
            gpu_layers="all",
            flags={"temp": 0.7, "jinja": "on"},
            extra_args=["--verbose"],
        )
        file = write_profile(paths, profile)
        write_profile(paths, Profile(name="Alpha", model="smol"))
        assert file == paths.profile_file("fast")
        assert read_profile(paths, "fast") == profile
        assert list_profile_names(paths) == ["Alpha", "fast"]
        assert profile_exists(paths, "fast")
        assert not profile_exists(paths, "slow")

    def test_writes_no_name_none_or_empty_values(self, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol"))
        text = paths.profile_file("fast").read_text(encoding="utf-8")
        assert text == 'model = "smol"\nhost = "127.0.0.1"\n'

    def test_skips_files_that_are_not_profiles(self, paths: Paths) -> None:
        paths.profiles_dir.mkdir(parents=True)
        (paths.profiles_dir / "-bad.toml").write_text("", encoding="utf-8")
        (paths.profiles_dir / "notes.txt").write_text("", encoding="utf-8")
        assert list_profile_names(paths) == []

    def test_reports_a_missing_profile(self, paths: Paths) -> None:
        with pytest.raises(YyamaError, match="There is no profile 'slow'"):
            read_profile(paths, "slow")

    def test_reports_a_file_that_is_not_valid(self, paths: Paths) -> None:
        paths.profiles_dir.mkdir(parents=True)
        paths.profile_file("fast").write_text(
            "model = 'smol'\n[flags]\nmlock = 'on'\n", encoding="utf-8"
        )
        with pytest.raises(YyamaError, match="flags: 'mlock' is not a flag"):
            read_profile(paths, "fast")

    def test_refuses_a_name_key_in_the_file(self, paths: Paths) -> None:
        paths.profiles_dir.mkdir(parents=True)
        paths.profile_file("fast").write_text("name = 'x'\nmodel = 'smol'\n", encoding="utf-8")
        with pytest.raises(YyamaError, match="the file name is the profile name"):
            read_profile(paths, "fast")

    def test_deletes(self, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol"))
        assert delete_profile_file(paths, "fast") == paths.profile_file("fast")
        assert list_profile_names(paths) == []
        with pytest.raises(YyamaError, match="There is no profile 'fast'"):
            delete_profile_file(paths, "fast")

    def test_renames(self, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol", port=9000))
        assert rename_profile_file(paths, "fast", "quick") == paths.profile_file("quick")
        assert list_profile_names(paths) == ["quick"]
        assert read_profile(paths, "quick") == Profile(name="quick", model="smol", port=9000)

    def test_renames_to_a_change_of_case(self, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol"))
        rename_profile_file(paths, "fast", "Fast")
        assert list_profile_names(paths) == ["Fast"]

    def test_rename_refuses_an_existing_target_and_a_missing_source(self, paths: Paths) -> None:
        write_profile(paths, Profile(name="fast", model="smol"))
        write_profile(paths, Profile(name="slow", model="smol"))
        with pytest.raises(YyamaError, match="A profile 'slow' exists already"):
            rename_profile_file(paths, "fast", "slow")
        with pytest.raises(YyamaError, match="There is no profile 'none'"):
            rename_profile_file(paths, "none", "other")
        with pytest.raises(YyamaError, match="not a valid profile name"):
            rename_profile_file(paths, "fast", "../x")


class TestSchemaVersion:
    """The `schema_version` key of the record files, the config and the profiles."""

    def test_a_json_file_is_written_without_the_key_and_as_pydantic_writes_it(
        self, paths: Paths
    ) -> None:
        # Version 1 has no key, so yyama 0.1.x, which refuses a key that it does not know, can
        # read the file. The text must be what 0.1.x wrote: the same indent, no escapes.
        server = RunningServer(
            name="fast", model="smol", install="b1-cpu", pid=7, host="gemüse.example", port=8080,
            started_at=NOW,
        )  # fmt: skip
        state = open_stores(paths).state.update(
            lambda current: current.model_copy(update={"servers": [server]})
        )
        text = paths.state_file.read_text(encoding="utf-8")
        assert "schema_version" not in text
        assert text == state.model_dump_json(indent=2) + "\n"

    def test_the_config_and_a_profile_are_written_without_the_key(self, paths: Paths) -> None:
        update_config(paths, lambda current: current.model_copy(update={"theme": "light"}))
        write_profile(paths, Profile(name="fast", model="smol"))
        assert "schema_version" not in paths.config_file.read_text(encoding="utf-8")
        assert "schema_version" not in paths.profile_file("fast").read_text(encoding="utf-8")

    def test_version_1_in_a_file_is_accepted(self, paths: Paths, file: Path) -> None:
        file.parent.mkdir(parents=True)
        file.write_text('{"schema_version": 1, "count": 3}', encoding="utf-8")
        assert JsonStore(file, Counter).read() == Counter(count=3)
        paths.home.mkdir(parents=True)
        paths.config_file.write_text('schema_version = 1\ntheme = "light"\n', encoding="utf-8")
        assert read_config(paths).theme == "light"
        paths.profiles_dir.mkdir()
        paths.profile_file("fast").write_text(
            'schema_version = 1\nmodel = "smol"\n', encoding="utf-8"
        )
        assert read_profile(paths, "fast").model == "smol"

    def test_a_json_file_of_a_newer_version_says_upgrade_and_is_not_changed(
        self, file: Path
    ) -> None:
        file.parent.mkdir(parents=True)
        # A key that this version does not know must not turn the message into "not valid".
        text = '{"schema_version": 2, "count": 3, "new_key": true}'
        file.write_text(text, encoding="utf-8")
        store = JsonStore(file, Counter)
        for action in (store.read, lambda: store.update(increment)):
            with pytest.raises(YyamaError, match="was written by a newer yyama") as caught:
                action()
            assert "file format 2" in caught.value.message
            assert "Upgrade yyama" in (caught.value.hint or "")
        assert file.read_text(encoding="utf-8") == text

    def test_the_config_of_a_newer_version_says_upgrade(self, paths: Paths) -> None:
        paths.home.mkdir(parents=True)
        text = 'schema_version = 2\nnew_key = "x"\n'
        paths.config_file.write_text(text, encoding="utf-8")
        with pytest.raises(YyamaError, match="was written by a newer yyama"):
            read_config(paths)
        with pytest.raises(YyamaError, match="was written by a newer yyama"):
            update_config(paths, lambda current: current)
        assert paths.config_file.read_text(encoding="utf-8") == text

    def test_a_profile_of_a_newer_version_says_upgrade(self, paths: Paths) -> None:
        paths.profiles_dir.mkdir(parents=True)
        paths.profile_file("fast").write_text(
            'schema_version = 3\nmodel = "smol"\nnew_key = 1\n', encoding="utf-8"
        )
        with pytest.raises(YyamaError, match="was written by a newer yyama") as caught:
            read_profile(paths, "fast")
        assert "file format 3" in caught.value.message

    @pytest.mark.parametrize("value", ['"2"', "0", "-1", "true", "1.5", "null"])
    def test_a_version_that_is_not_a_number_of_1_or_more_is_not_valid(
        self, file: Path, value: str
    ) -> None:
        file.parent.mkdir(parents=True)
        file.write_text(f'{{"schema_version": {value}, "count": 3}}', encoding="utf-8")
        with pytest.raises(YyamaError, match="schema_version: must be a whole number"):
            JsonStore(file, Counter).read()

    def test_from_version_2_on_the_key_is_written_first_and_read_back(
        self, paths: Paths, file: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(store_module, "SCHEMA_VERSION", 2)

        store = JsonStore(file, Counter)
        store.update(increment)
        assert file.read_text(encoding="utf-8") == '{\n  "schema_version": 2,\n  "count": 1\n}\n'
        assert store.read() == Counter(count=1)

        config = update_config(paths, lambda current: current.model_copy(update={"theme": "light"}))
        assert paths.config_file.read_text(encoding="utf-8").startswith("schema_version = 2\n")
        assert read_config(paths) == config

        profile = Profile(name="fast", model="smol", flags={"temp": 0.7})
        write_profile(paths, profile)
        text = paths.profile_file("fast").read_text(encoding="utf-8")
        assert text.startswith("schema_version = 2\n")
        assert read_profile(paths, "fast") == profile

    def test_a_file_without_the_key_is_read_by_a_later_version(
        self, file: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        JsonStore(file, Counter).update(increment)
        monkeypatch.setattr(store_module, "SCHEMA_VERSION", 2)
        assert JsonStore(file, Counter).read() == Counter(count=1)
