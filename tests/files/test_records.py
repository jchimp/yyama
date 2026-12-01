"""Tests of the record functions: register, look up, list, rename, remove."""

import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.files.gguf_files import add_file
from tests.support import FakeClock
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import ModelSource, Profile, RunningServer
from yyama.core.store import open_stores, write_profile
from yyama.files.records import (
    STATUS_MISSING,
    STATUS_OK,
    get_model,
    list_models,
    plan_removal,
    register_file,
    remove_model,
    rename_model,
)


def _server(name: str, model: str, mmproj: str | None = None) -> RunningServer:
    return RunningServer(
        name=name,
        model=model,
        mmproj=mmproj,
        install="b1-cpu",
        pid=4242,
        host="127.0.0.1",
        port=8080,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _run_servers(paths: Paths, *servers: RunningServer) -> None:
    open_stores(paths).state.update(lambda s: s.model_copy(update={"servers": list(servers)}))


def test_register_reads_metadata_and_uses_the_clock(paths: Paths, fake_clock: FakeClock) -> None:
    add_file(paths, "user/repo/Smol-Q4_K_M.gguf", pad_bytes=100)

    result = register_file(paths, "user/repo/Smol-Q4_K_M.gguf", clock=fake_clock)

    model = result.model
    assert result.warnings == ()
    assert model.alias == "smol-q4_k_m"
    assert model.file == "user/repo/Smol-Q4_K_M.gguf"
    assert model.kind == "model"
    assert model.added_at == fake_clock.now()
    assert model.size_bytes > 100
    assert (model.architecture, model.context_length, model.block_count) == ("llama", 4096, 32)
    assert (model.quantization, model.display_name) == ("Q4_K_M", "Test Model")
    assert open_stores(paths).models.read().models == [model]


def test_register_accepts_an_absolute_path(paths: Paths) -> None:
    file = add_file(paths, "a.gguf")

    assert register_file(paths, file).model.file == "a.gguf"


def test_register_with_alias_source_and_projector(paths: Paths) -> None:
    add_file(paths, "a.gguf")
    source = ModelSource(repo="user/repo", quant="Q4_K_M", filename="a.gguf")

    model = register_file(paths, "a.gguf", alias="Smol", source=source, mmproj="smol-proj").model

    assert (model.alias, model.source, model.mmproj) == ("Smol", source, "smol-proj")


def test_register_marks_a_projector(paths: Paths) -> None:
    add_file(paths, "mmproj-F16.gguf")

    assert register_file(paths, "mmproj-F16.gguf").model.kind == "mmproj"


def test_register_makes_derived_aliases_unique(paths: Paths) -> None:
    add_file(paths, "one/Model.gguf")
    add_file(paths, "two/model.gguf")

    first = register_file(paths, "one/Model.gguf").model
    second = register_file(paths, "two/model.gguf").model

    assert (first.alias, second.alias) == ("model", "model-2")


def test_register_a_file_that_cannot_be_parsed_gives_a_warning(paths: Paths) -> None:
    bad = paths.model_path("bad.gguf")
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"junk")

    result = register_file(paths, "bad.gguf")

    assert result.model.alias == "bad"
    assert result.model.architecture is None
    assert result.model.size_bytes == 4
    assert len(result.warnings) == 1
    assert "bad.gguf" in result.warnings[0]


def test_register_again_keeps_alias_source_and_time(paths: Paths, fake_clock: FakeClock) -> None:
    add_file(paths, "a.gguf")
    source = ModelSource(repo="user/repo", filename="a.gguf")
    first = register_file(paths, "a.gguf", clock=fake_clock, source=source, mmproj="p").model
    fake_clock.advance(60)

    again = register_file(paths, "a.gguf", clock=fake_clock).model

    assert again == first
    assert len(open_stores(paths).models.read().models) == 1


@pytest.mark.parametrize(
    ("file", "alias"),
    [
        ("nothing.gguf", None),
        ("notes.txt", None),
        ("Big-00002-of-00003.gguf", None),
        ("../outside.gguf", None),
        ("b.gguf", "bad alias"),
        ("b.gguf", "TAKEN"),
    ],
)
def test_register_rejects_bad_input(paths: Paths, file: str, alias: str | None) -> None:
    add_file(paths, "a.gguf")
    add_file(paths, "b.gguf")
    paths.model_path("notes.txt").write_text("x")
    paths.model_path("Big-00002-of-00003.gguf").write_bytes(b"x")
    register_file(paths, "a.gguf", alias="taken")

    with pytest.raises(YyamaError):
        register_file(paths, file, alias=alias)


def test_register_rejects_an_absolute_path_outside_the_models_folder(paths: Paths) -> None:
    outside = add_file(paths, "a.gguf").rename(paths.home / "outside.gguf")

    with pytest.raises(YyamaError, match="outside the models folder"):
        register_file(paths, outside)


def test_register_a_model_in_parts_sums_the_size_and_warns_of_a_missing_part(
    paths: Paths,
) -> None:
    add_file(paths, "Big-00001-of-00003.gguf", pad_bytes=1000)
    add_file(paths, "Big-00002-of-00003.gguf", pad_bytes=1000)

    result = register_file(paths, "Big-00001-of-00003.gguf")

    assert result.model.alias == "big"
    assert result.model.size_bytes > 2000
    assert any("2 of 3 parts" in warning for warning in result.warnings)


def test_get_model_finds_by_alias_case_path_and_name(paths: Paths) -> None:
    add_file(paths, "user/repo/Model.gguf")
    register_file(paths, "user/repo/Model.gguf", alias="Fast")

    for ref in ("Fast", "fast", "user/repo/Model.gguf", "Model.gguf", "user\\repo\\Model.gguf"):
        assert get_model(paths, ref).model.alias == "Fast"
    assert get_model(paths, str(paths.model_path("user/repo/Model.gguf"))).model.alias == "Fast"


def test_get_model_unknown_lists_the_aliases(paths: Paths) -> None:
    with pytest.raises(YyamaError, match="no local file 'x'") as empty:
        get_model(paths, "x")
    assert empty.value.hint == "There are no local files."
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf")

    with pytest.raises(YyamaError) as known:
        get_model(paths, "x")

    assert known.value.hint == "Known aliases: a."


def test_list_has_a_status_and_keeps_a_record_whose_file_is_gone(paths: Paths) -> None:
    add_file(paths, "b.gguf")
    gone = add_file(paths, "a.gguf")
    register_file(paths, "b.gguf")
    register_file(paths, "a.gguf")
    gone.unlink()

    entries = list_models(paths)

    assert [(e.model.alias, e.status) for e in entries] == [
        ("a", STATUS_MISSING),
        ("b", STATUS_OK),
    ]
    assert entries[0].missing
    assert entries[1].path == paths.model_path("b.gguf")


def test_rename_changes_the_alias_and_the_projector_links(paths: Paths) -> None:
    add_file(paths, "model.gguf")
    add_file(paths, "mmproj-F16.gguf")
    register_file(paths, "mmproj-F16.gguf", alias="proj")
    register_file(paths, "model.gguf", alias="main", mmproj="proj")

    result = rename_model(paths, "proj", "vision")

    assert (result.old_alias, result.model.alias) == ("proj", "vision")
    assert get_model(paths, "main").model.mmproj == "vision"
    assert not result.still_named_by.in_use


def test_rename_allows_a_change_of_case_only(paths: Paths) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="foo")

    assert rename_model(paths, "foo", "Foo").model.alias == "Foo"


@pytest.mark.parametrize(("ref", "new"), [("one", "bad name"), ("one", "TWO"), ("nothing", "x")])
def test_rename_rejects_a_bad_unknown_or_used_alias(paths: Paths, ref: str, new: str) -> None:
    add_file(paths, "a.gguf")
    add_file(paths, "b.gguf")
    register_file(paths, "a.gguf", alias="one")
    register_file(paths, "b.gguf", alias="two")

    with pytest.raises(YyamaError):
        rename_model(paths, ref, new)

    assert [e.model.alias for e in list_models(paths)] == ["one", "two"]


def test_rename_reports_the_profiles_and_servers_that_still_use_the_old_alias(
    paths: Paths,
) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="old")
    write_profile(paths, Profile(name="fast", model="old"))
    _run_servers(paths, _server("fast", "old"))

    result = rename_model(paths, "old", "new")

    assert [(u.kind, u.name) for u in result.still_named_by.users] == [
        ("profile", "fast"),
        ("server", "fast"),
    ]
    # Profiles are not changed, as in the reference.
    assert tomllib.loads(paths.profile_file("fast").read_text())["model"] == "old"


def test_remove_deletes_the_file_and_the_record(paths: Paths) -> None:
    file = add_file(paths, "user/repo/a.gguf")
    other = add_file(paths, "b.gguf")
    register_file(paths, "user/repo/a.gguf", alias="a")
    register_file(paths, "b.gguf", alias="b")

    plan = remove_model(paths, "a")

    assert [f.path for f in plan.files] == [file]
    assert plan.total_bytes == plan.files[0].size_bytes
    assert not file.exists()
    assert other.exists()
    assert [e.model.alias for e in list_models(paths)] == ["b"]


def test_plan_removal_deletes_nothing(paths: Paths) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf")

    plan = plan_removal(paths, "a")

    assert [f.path for f in plan.files] == [file]
    assert file.exists()
    assert len(list_models(paths)) == 1


def test_remove_a_record_whose_file_is_missing_works(paths: Paths) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf")
    file.unlink()

    plan = remove_model(paths, "a")

    assert plan.files == ()
    assert list_models(paths) == []


def test_remove_deletes_all_parts_and_not_a_similar_name(paths: Paths) -> None:
    parts = [add_file(paths, f"Big-0000{n}-of-00002.gguf") for n in (1, 2)]
    similar = add_file(paths, "Big-2-00001-of-00002.gguf")
    register_file(paths, "Big-00001-of-00002.gguf")

    plan = remove_model(paths, "big")

    assert sorted(f.path for f in plan.files) == sorted(parts)
    assert not any(part.exists() for part in parts)
    assert similar.exists()


def test_remove_refuses_a_file_that_a_profile_uses(paths: Paths) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")
    write_profile(paths, Profile(name="fast", model="x", draft_model="a"))

    with pytest.raises(YyamaError, match=r"profile 'fast' \(draft_model\)"):
        remove_model(paths, "a")

    assert file.exists()
    assert len(list_models(paths)) == 1


def test_remove_refuses_a_file_that_a_running_server_uses(paths: Paths) -> None:
    file = add_file(paths, "a.gguf")
    register_file(paths, "a.gguf", alias="a")
    _run_servers(paths, _server("srv", "m", mmproj="a"))

    with pytest.raises(YyamaError, match=r"server 'srv' \(mmproj, PID 4242\)") as error:
        remove_model(paths, "a")

    assert error.value.hint is not None
    assert "yyama stop srv" in error.value.hint
    assert file.exists()


def test_remove_clears_the_projector_link_of_other_records(paths: Paths) -> None:
    add_file(paths, "model.gguf")
    add_file(paths, "mmproj-F16.gguf")
    register_file(paths, "mmproj-F16.gguf", alias="proj")
    register_file(paths, "model.gguf", alias="main", mmproj="proj")

    remove_model(paths, "proj")

    assert get_model(paths, "main").model.mmproj is None


def test_remove_never_deletes_through_a_link_that_leaves_the_models_folder(
    paths: Paths, tmp_path: Path
) -> None:
    elsewhere = Paths(tmp_path / "out", tmp_path / "out", tmp_path / "out")
    outside = add_file(elsewhere, "x.gguf")
    paths.models_dir.mkdir(parents=True)
    link = paths.models_dir / "linked"
    try:
        link.symlink_to(outside.parent, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not allowed here")
    register_file(paths, "linked/x.gguf")

    with pytest.raises(YyamaError, match="Refused"):
        remove_model(paths, "x")

    assert outside.exists()
