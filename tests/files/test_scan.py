"""Tests of the scan of the models folder."""

import json

from tests.files.gguf_files import add_file
from tests.support import FakeClock
from yyama.core.paths import Paths
from yyama.core.store import open_stores
from yyama.files.records import list_models, register_file
from yyama.files.scan import scan


def test_scan_of_a_folder_that_does_not_exist_is_empty(paths: Paths) -> None:
    result = scan(paths)

    assert (result.added, result.missing, result.warnings) == ((), (), ())
    assert not paths.models_file.exists()


def test_scan_registers_each_gguf_file_with_metadata_and_ignores_others(
    paths: Paths, fake_clock: FakeClock
) -> None:
    add_file(paths, "Top-Q8_0.gguf")
    add_file(paths, "user/repo/Deep.GGUF")
    paths.model_path("readme.txt").write_text("x")
    paths.model_path("user/repo/model.gguf.incomplete").write_bytes(b"x")

    result = scan(paths, clock=fake_clock)

    assert [m.alias for m in result.added] == ["top-q8_0", "deep"]
    assert [m.file for m in result.added] == ["Top-Q8_0.gguf", "user/repo/Deep.GGUF"]
    assert all(m.added_at == fake_clock.now() for m in result.added)
    assert all(m.architecture == "llama" and m.context_length == 4096 for m in result.added)
    assert [e.model.alias for e in list_models(paths)] == ["deep", "top-q8_0"]


def test_scan_gives_different_aliases_to_two_files_with_the_same_name(paths: Paths) -> None:
    add_file(paths, "one/model.gguf")
    add_file(paths, "two/model.gguf")

    scan(paths)

    assert [e.model.alias for e in list_models(paths)] == ["model", "model-2"]


def test_scan_does_not_write_models_json_when_nothing_changed(paths: Paths) -> None:
    add_file(paths, "a.gguf")
    scan(paths)
    before = paths.models_file.read_text(encoding="utf-8")
    paths.models_file.write_text(before + "\n", encoding="utf-8")

    result = scan(paths)

    assert result.added == ()
    assert paths.models_file.read_text(encoding="utf-8") == before + "\n"


def test_scan_keeps_a_record_whose_file_is_gone_and_does_not_reuse_its_alias(
    paths: Paths,
) -> None:
    gone = add_file(paths, "a/model.gguf")
    scan(paths)
    gone.unlink()
    add_file(paths, "b/model.gguf")

    result = scan(paths)

    assert [m.alias for m in result.missing] == ["model"]
    assert [m.alias for m in result.added] == ["model-2"]
    assert [(e.model.alias, e.status) for e in list_models(paths)] == [
        ("model", "file missing"),
        ("model-2", "ok"),
    ]


def test_scan_refreshes_the_size_of_a_file_that_was_replaced(paths: Paths) -> None:
    add_file(paths, "a.gguf")
    scan(paths)
    add_file(paths, "a.gguf", pad_bytes=5000)

    result = scan(paths)

    assert result.added == ()
    assert open_stores(paths).models.read().models[0].size_bytes > 5000


def test_scan_makes_one_model_of_the_parts_with_the_first_part_as_the_file(
    paths: Paths,
) -> None:
    for number in (1, 2, 3):
        add_file(paths, f"Big-Model-0000{number}-of-00003.gguf", pad_bytes=1000)

    result = scan(paths)

    assert [(m.alias, m.file) for m in result.added] == [
        ("big-model", "Big-Model-00001-of-00003.gguf")
    ]
    assert result.added[0].size_bytes > 3000
    assert result.warnings == ()


def test_scan_warns_about_a_missing_part_and_a_missing_first_part(paths: Paths) -> None:
    add_file(paths, "A-00001-of-00003.gguf")
    add_file(paths, "A-00003-of-00003.gguf")
    add_file(paths, "B-00002-of-00002.gguf")

    result = scan(paths)

    assert [m.alias for m in result.added] == ["a"]
    assert any("A-00001-of-00003.gguf has 2 of 3 parts" in w for w in result.warnings)
    assert any("Ignored B-00002-of-00002.gguf" in w for w in result.warnings)


def test_scan_of_two_splits_of_one_name_does_not_mix_them(paths: Paths) -> None:
    add_file(paths, "x/M-00001-of-00002.gguf")
    add_file(paths, "x/M-00002-of-00002.gguf")
    add_file(paths, "y/M-00001-of-00002.gguf")
    add_file(paths, "y/M-00002-of-00002.gguf")

    result = scan(paths)

    assert [m.file for m in result.added] == ["x/M-00001-of-00002.gguf", "y/M-00001-of-00002.gguf"]
    assert result.warnings == ()


def test_scan_registers_a_file_that_cannot_be_parsed_with_a_warning(paths: Paths) -> None:
    add_file(paths, "good.gguf")
    bad = paths.model_path("bad.gguf")
    bad.write_bytes(b"not gguf")

    result = scan(paths)

    by_alias = {m.alias: m for m in result.added}
    assert by_alias["good"].architecture == "llama"
    assert by_alias["bad"].architecture is None
    assert by_alias["bad"].size_bytes == 8
    assert len(result.warnings) == 1
    assert "bad.gguf" in result.warnings[0]


def test_scan_does_not_read_the_metadata_of_a_file_that_has_a_record(paths: Paths) -> None:
    add_file(paths, "a.gguf")
    register_file(paths, "a.gguf")
    # Same size, so a re-read would be the only way to see a change.
    data = paths.model_path("a.gguf").read_bytes()
    paths.model_path("a.gguf").write_bytes(b"x" * len(data))

    result = scan(paths)

    assert result.warnings == ()
    assert json.loads(paths.models_file.read_text())["models"][0]["architecture"] == "llama"


def test_scan_marks_a_projector(paths: Paths) -> None:
    add_file(paths, "mmproj-F16.gguf")

    assert scan(paths).added[0].kind == "mmproj"
