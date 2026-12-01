import pytest

from tests.profiles.support import add_install, add_model, add_server
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.store import profile_exists, read_config, read_profile, update_config
from yyama.profiles.rules import (
    KEEP,
    ProfileChanges,
    create_profile,
    delete_profile,
    edit_profile,
    ensure_model_profile,
    list_profiles,
    missing_file_warning,
    parse_gpu_layers,
    plan_delete,
    rename_profile,
    set_default_profile,
)


def set_default(paths: Paths, name: str | None) -> None:
    def change(config):  # noqa: ANN001, ANN202
        config.default_profile = name
        return config

    update_config(paths, change)


@pytest.fixture
def seeded(paths: Paths) -> Paths:
    add_model(paths, "qwen")
    add_model(paths, "other")
    add_model(paths, "proj", kind="mmproj")
    add_install(paths, "b1-cpu")
    return paths


class TestParseGpuLayers:
    def test_accepts_words_and_numbers(self) -> None:
        assert parse_gpu_layers("auto") == "auto"
        assert parse_gpu_layers("ALL") == "all"
        assert parse_gpu_layers("0") == 0
        assert parse_gpu_layers("33") == 33

    @pytest.mark.parametrize("text", ["-1", "1.5", "many", "", "1e3"])
    def test_refuses_the_rest(self, text: str) -> None:
        with pytest.raises(YyamaError, match="GPU layers"):
            parse_gpu_layers(text)


class TestCreate:
    def test_writes_the_file_with_all_fields(self, seeded: Paths) -> None:
        profile = create_profile(
            seeded,
            name="fast",
            model="qwen",
            install="b1-cpu",
            port=9000,
            ctx_size=4096,
            gpu_layers="all",
            threads=4,
            mmproj="proj",
            draft_model="other",
            flags={"temp": 0.7},
            extra_args=["--jinja"],
        )
        assert read_profile(seeded, "fast") == profile
        assert profile.flags == {"temp": 0.7}
        assert profile.extra_args == ["--jinja"]

    def test_refuses_a_name_that_exists(self, seeded: Paths) -> None:
        create_profile(seeded, name="fast", model="qwen")
        with pytest.raises(YyamaError, match="exists already"):
            create_profile(seeded, name="fast", model="other")

    def test_refuses_a_bad_name_without_writing(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="not a valid profile name"):
            create_profile(seeded, name="../config", model="qwen")
        assert not seeded.profiles_dir.exists()

    def test_refuses_an_unknown_model_and_lists_the_known_ones(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError) as error:
            create_profile(seeded, name="x", model="nope")
        assert "No local model has the alias 'nope'" in error.value.message
        assert error.value.hint == "Known aliases: other, qwen."
        assert not profile_exists(seeded, "x")

    def test_says_pull_when_there_are_no_models(self, paths: Paths) -> None:
        with pytest.raises(YyamaError) as error:
            create_profile(paths, name="x", model="nope")
        assert error.value.hint is not None
        assert "yyama pull" in error.value.hint

    def test_refuses_a_projector_as_model_and_a_model_as_projector(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="is a multimodal projector, not a model"):
            create_profile(seeded, name="x", model="proj")
        with pytest.raises(YyamaError, match="is a model, not a multimodal projector"):
            create_profile(seeded, name="x", model="qwen", mmproj="other")
        with pytest.raises(YyamaError, match="not a model"):
            create_profile(seeded, name="x", model="qwen", draft_model="proj")

    def test_refuses_an_unknown_install(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError) as error:
            create_profile(seeded, name="x", model="qwen", install="b9-cuda")
        assert "b9-cuda" in error.value.message
        assert error.value.hint == "Installed: b1-cpu."

    def test_refuses_an_unknown_install_when_none_exist(self, paths: Paths) -> None:
        add_model(paths, "qwen")
        with pytest.raises(YyamaError) as error:
            create_profile(paths, name="x", model="qwen", install="b9-cuda")
        assert error.value.hint is not None
        assert "llama install" in error.value.hint

    def test_refuses_an_invalid_field(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="port"):
            create_profile(seeded, name="x", model="qwen", port=70000)


class TestMissingFileWarning:
    def test_warns_when_the_record_has_no_file(self, paths: Paths) -> None:
        add_model(paths, "gone", create_file=False)
        warning = missing_file_warning(paths, "gone")
        assert warning is not None
        assert "the file of the model 'gone' was not found" in warning
        assert "cannot start until the file is back" in warning

    def test_no_warning_when_the_file_exists_or_no_record(self, seeded: Paths) -> None:
        assert missing_file_warning(seeded, "qwen") is None
        assert missing_file_warning(seeded, "unknown") is None

    def test_a_profile_can_be_created_for_a_missing_file(self, paths: Paths) -> None:
        add_model(paths, "gone", create_file=False)
        assert create_profile(paths, name="p", model="gone").model == "gone"


class TestEdit:
    def test_changes_and_clears_fields(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen", port=9000, mmproj="proj", ctx_size=100)
        edited = edit_profile(
            seeded, "p", ProfileChanges(port=None, mmproj=None, threads=4, host="0.0.0.0")
        )
        assert edited.port is None
        assert edited.mmproj is None
        assert edited.threads == 4
        assert edited.host == "0.0.0.0"
        assert edited.ctx_size == 100
        assert read_profile(seeded, "p") == edited

    def test_flags_are_merged_and_unset(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen", flags={"temp": 0.7, "top-k": 10})
        edited = edit_profile(
            seeded, "p", ProfileChanges(set_flags={"top-p": 0.9}, unset_flags=("temp",))
        )
        assert edited.flags == {"top-k": 10, "top-p": 0.9}

    def test_extra_args_replace_or_clear(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen", extra_args=["--a"])
        assert edit_profile(seeded, "p", ProfileChanges(extra_args=["--b"])).extra_args == ["--b"]
        assert edit_profile(seeded, "p", ProfileChanges(extra_args=[])).extra_args == []

    def test_an_edit_that_names_nothing_keeps_the_profile(self, seeded: Paths) -> None:
        created = create_profile(seeded, name="p", model="qwen", flags={"temp": 1.0})
        assert ProfileChanges().changed_fields() == []
        assert edit_profile(seeded, "p", ProfileChanges()) == created

    def test_checks_only_the_changed_references(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen", mmproj="proj")
        # Remove the model record behind the profile; editing another field still works.
        from yyama.core.schemas import ModelsFile
        from yyama.core.store import open_stores

        def drop(current: ModelsFile) -> ModelsFile:
            current.models = [m for m in current.models if m.alias != "qwen"]
            return current

        open_stores(seeded).models.update(drop)
        assert edit_profile(seeded, "p", ProfileChanges(port=9000)).port == 9000
        with pytest.raises(YyamaError, match="No local model has the alias 'nope'"):
            edit_profile(seeded, "p", ProfileChanges(model="nope"))
        assert edit_profile(seeded, "p", ProfileChanges(model="other")).model == "other"

    def test_refuses_a_changed_reference_that_does_not_exist(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        with pytest.raises(YyamaError, match="No local projector has the alias 'nope'"):
            edit_profile(seeded, "p", ProfileChanges(mmproj="nope"))
        with pytest.raises(YyamaError, match="has the id 'b9-cuda'"):
            edit_profile(seeded, "p", ProfileChanges(install="b9-cuda"))
        assert read_profile(seeded, "p").mmproj is None

    def test_refuses_an_invalid_result_and_a_missing_profile(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        with pytest.raises(YyamaError, match="port"):
            edit_profile(seeded, "p", ProfileChanges(port=0))
        with pytest.raises(YyamaError, match="There is no profile 'nope'"):
            edit_profile(seeded, "nope", ProfileChanges(port=1))

    def test_keep_is_the_default_of_every_field(self) -> None:
        assert ProfileChanges().model is KEEP


class TestRename:
    def test_renames_the_file(self, seeded: Paths) -> None:
        create_profile(seeded, name="old", model="qwen", port=9000)
        result = rename_profile(seeded, "old", "new")
        assert result.profile.name == "new"
        assert result.profile.port == 9000
        assert not result.default_updated
        assert not profile_exists(seeded, "old")
        assert profile_exists(seeded, "new")

    def test_the_default_follows_the_new_name(self, seeded: Paths) -> None:
        create_profile(seeded, name="old", model="qwen")
        set_default_profile(seeded, "old")
        assert rename_profile(seeded, "old", "new").default_updated
        assert read_config(seeded).default_profile == "new"

    def test_another_default_is_left_alone(self, seeded: Paths) -> None:
        create_profile(seeded, name="old", model="qwen")
        create_profile(seeded, name="keep", model="qwen")
        set_default_profile(seeded, "keep")
        assert not rename_profile(seeded, "old", "new").default_updated
        assert read_config(seeded).default_profile == "keep"

    def test_refuses_a_name_that_exists_and_the_same_name(self, seeded: Paths) -> None:
        create_profile(seeded, name="a", model="qwen")
        create_profile(seeded, name="b", model="qwen")
        with pytest.raises(YyamaError, match="exists already"):
            rename_profile(seeded, "a", "b")
        with pytest.raises(YyamaError, match="same as the old name"):
            rename_profile(seeded, "a", "a")
        with pytest.raises(YyamaError, match="not a valid profile name"):
            rename_profile(seeded, "a", "bad name")

    def test_refuses_a_profile_with_a_running_server(self, seeded: Paths) -> None:
        create_profile(seeded, name="live", model="qwen")
        add_server(seeded, "live", pid=77)
        with pytest.raises(YyamaError) as error:
            rename_profile(seeded, "live", "other-name")
        assert "Cannot rename the profile 'live'" in error.value.message
        assert "PID 77" in error.value.message
        assert error.value.hint == "Stop it first: yyama stop live"
        assert profile_exists(seeded, "live")

    def test_refuses_a_missing_profile(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="There is no profile 'nope'"):
            rename_profile(seeded, "nope", "x")


class TestDelete:
    def test_deletes_and_clears_the_default(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        set_default_profile(seeded, "p")
        plan = delete_profile(seeded, "p")
        assert plan.was_default
        assert not profile_exists(seeded, "p")
        assert read_config(seeded).default_profile is None

    def test_keeps_another_default(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        create_profile(seeded, name="q", model="qwen")
        set_default_profile(seeded, "q")
        assert not delete_profile(seeded, "p").was_default
        assert read_config(seeded).default_profile == "q"

    def test_a_plan_changes_nothing(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        set_default(seeded, "p")
        plan = plan_delete(seeded, "p")
        assert plan.was_default
        assert plan.file == seeded.profile_file("p")
        assert profile_exists(seeded, "p")
        assert read_config(seeded).default_profile == "p"

    def test_refuses_a_profile_with_a_running_server(self, seeded: Paths) -> None:
        create_profile(seeded, name="live", model="qwen")
        add_server(seeded, "live")
        with pytest.raises(YyamaError, match="Cannot delete the profile 'live'"):
            plan_delete(seeded, "live")
        with pytest.raises(YyamaError, match="Cannot delete"):
            delete_profile(seeded, "live")
        assert profile_exists(seeded, "live")

    def test_a_server_of_another_profile_does_not_block(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        add_server(seeded, "other")
        delete_profile(seeded, "p")

    def test_deletes_a_file_that_is_not_valid(self, seeded: Paths) -> None:
        seeded.profiles_dir.mkdir(parents=True)
        seeded.profile_file("broken").write_text("port = 'x'\n", encoding="utf-8")
        delete_profile(seeded, "broken")
        assert not profile_exists(seeded, "broken")

    def test_refuses_a_missing_profile(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="There is no profile 'nope'"):
            plan_delete(seeded, "nope")


class TestDefault:
    def test_sets_the_default(self, seeded: Paths) -> None:
        create_profile(seeded, name="p", model="qwen")
        assert set_default_profile(seeded, "p").name == "p"
        assert read_config(seeded).default_profile == "p"

    def test_refuses_a_missing_or_broken_profile(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="There is no profile"):
            set_default_profile(seeded, "nope")
        seeded.profiles_dir.mkdir(parents=True)
        seeded.profile_file("broken").write_text("port = 'x'\n", encoding="utf-8")
        with pytest.raises(YyamaError, match="not valid"):
            set_default_profile(seeded, "broken")
        assert read_config(seeded).default_profile is None


class TestList:
    def test_empty(self, paths: Paths) -> None:
        result = list_profiles(paths)
        assert result.rows == []
        assert result.broken == []
        assert result.default_profile is None

    def test_marks_default_and_running_and_reports_broken(self, seeded: Paths) -> None:
        create_profile(seeded, name="b", model="qwen")
        create_profile(seeded, name="a", model="qwen")
        set_default_profile(seeded, "a")
        add_server(seeded, "b")
        seeded.profile_file("broken").write_text("port = 'x'\n", encoding="utf-8")
        result = list_profiles(seeded)
        assert [(r.profile.name, r.is_default, r.running) for r in result.rows] == [
            ("a", True, False),
            ("b", False, True),
        ]
        assert [item.name for item in result.broken] == ["broken"]
        assert "not valid" in result.broken[0].error


class TestEnsureModelProfile:
    def test_creates_a_profile_with_default_settings(self, seeded: Paths) -> None:
        profile = ensure_model_profile(seeded, "qwen")
        assert (profile.name, profile.model, profile.mmproj) == ("qwen", "qwen", None)
        assert profile_exists(seeded, "qwen")

    def test_links_the_pulled_projector(self, paths: Paths) -> None:
        add_model(paths, "proj", kind="mmproj")
        add_model(paths, "vision", mmproj="proj")
        assert ensure_model_profile(paths, "vision").mmproj == "proj"

    def test_ignores_a_link_whose_record_is_gone(self, paths: Paths) -> None:
        add_model(paths, "vision", mmproj="gone")
        assert ensure_model_profile(paths, "vision").mmproj is None

    def test_returns_an_edited_profile_unchanged(self, seeded: Paths) -> None:
        create_profile(seeded, name="qwen", model="other", port=9000)
        assert ensure_model_profile(seeded, "qwen").port == 9000

    def test_refuses_an_unknown_model(self, seeded: Paths) -> None:
        with pytest.raises(YyamaError, match="No local model"):
            ensure_model_profile(seeded, "nope")
