"""Tests of `pull_model` with a fake hub: choice, files on disk, records, progress, cancel."""

import threading
from pathlib import Path

import pytest

from tests.hf.fake_hub import FakeHub
from tests.support import FakeClock
from yyama.core.errors import YyamaError
from yyama.core.paths import Paths
from yyama.core.schemas import ModelSource
from yyama.core.store import open_stores
from yyama.files.records import get_model, list_models
from yyama.hf.model import PullCancelledError, RepoFile
from yyama.hf.pull import (
    PullProgress,
    default_pull_alias,
    local_model_path,
    pull_model,
)

REPO = "user/Smol-GGUF"
SIZE = 4000


def _hub(*names: str) -> FakeHub:
    hub = FakeHub()
    hub.add_repo(REPO, [RepoFile(name, SIZE) for name in names])
    return hub


def _plenty(_folder: Path) -> int:
    return 10**12


def test_pull_downloads_into_user_repo_folder_and_registers(
    paths: Paths, fake_clock: FakeClock
) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "Smol-Q8_0.gguf", "README.md")

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M", clock=fake_clock)

    path = paths.models_dir / "user" / "Smol-GGUF" / "Smol-Q4_K_M.gguf"
    assert result.status == "downloaded"
    assert result.file_path == path
    assert path.stat().st_size == SIZE
    assert result.model.file == "user/Smol-GGUF/Smol-Q4_K_M.gguf"
    assert result.model.alias == "smol-q4_k_m"
    assert result.model.source == ModelSource(
        repo=REPO, quant="Q4_K_M", filename="Smol-Q4_K_M.gguf"
    )
    assert result.model.added_at == fake_clock.now()
    assert result.projector is None
    assert hub.downloads == [(REPO, "Smol-Q4_K_M.gguf")]
    assert [p.name for p in path.parent.iterdir()] == ["Smol-Q4_K_M.gguf"]


def test_pull_uses_the_alias_and_the_file_option(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "Smol-Q8_0.gguf")

    result = pull_model(hub, paths, REPO, file="Smol-Q8_0.gguf", alias="small")

    assert result.model.alias == "small"
    assert result.model.source is not None
    assert result.model.source.filename == "Smol-Q8_0.gguf"


def test_pull_with_two_models_and_no_quant_fails_with_the_choices(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "Smol-Q8_0.gguf")

    with pytest.raises(YyamaError, match="has 2 models") as error:
        pull_model(hub, paths, REPO)

    assert f"yyama pull {REPO}:Q8_0" in error.value.message
    assert hub.downloads == []


def test_pull_registers_the_projector_first_and_links_it(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-BF16.gguf", "mmproj-F16.gguf")

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M")

    assert result.projector is not None
    assert result.projector.kind == "mmproj"
    # The repository name is in the alias: `mmproj-f16` alone says nothing about the model.
    assert result.projector.alias == "smol-mmproj-f16"
    assert result.model.mmproj == "smol-mmproj-f16"
    assert hub.downloads == [(REPO, "mmproj-F16.gguf"), (REPO, "Smol-Q4_K_M.gguf")]
    assert [e.model.alias for e in list_models(paths)] == ["smol-mmproj-f16", "smol-q4_k_m"]


def test_pull_with_no_mmproj_pulls_none(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M", no_mmproj=True)

    assert result.projector is None
    assert result.model.mmproj is None
    assert hub.downloads == [(REPO, "Smol-Q4_K_M.gguf")]


def test_pull_with_mmproj_chooses_that_projector(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf", "mmproj-F32.gguf")

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M", mmproj="mmproj-F32.gguf")

    assert result.projector is not None
    assert result.projector.file == "user/Smol-GGUF/mmproj-F32.gguf"


def test_pull_refuses_mmproj_with_no_mmproj_and_a_projector_as_the_model(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")

    with pytest.raises(YyamaError, match="not both"):
        pull_model(hub, paths, f"{REPO}:Q4_K_M", mmproj="mmproj-F16.gguf", no_mmproj=True)
    with pytest.raises(YyamaError, match="chosen file is a projector"):
        pull_model(hub, paths, REPO, file="mmproj-F16.gguf", mmproj="mmproj-F16.gguf")
    assert hub.downloads == []


def test_pull_of_a_projector_alone_gets_an_alias_with_the_repository_name(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")

    result = pull_model(hub, paths, REPO, file="mmproj-F16.gguf")

    assert result.model.kind == "mmproj"
    assert result.model.alias == "smol-mmproj-f16"
    assert result.projector is None


def test_pull_of_a_split_model_downloads_all_parts_and_registers_the_first(paths: Paths) -> None:
    hub = _hub("Big-Q4_0-00001-of-00003.gguf", "Big-Q4_0-00002-of-00003.gguf")
    hub.repos[REPO].append(RepoFile("Big-Q4_0-00003-of-00003.gguf", SIZE))

    result = pull_model(hub, paths, f"{REPO}:Q4_0")

    assert result.model.file == "user/Smol-GGUF/Big-Q4_0-00001-of-00003.gguf"
    assert result.model.size_bytes == 3 * SIZE
    assert result.model.alias == "big-q4_0"
    # The first part comes last, so no scan sees a model before all its parts are there.
    assert [path for _, path in hub.downloads] == [
        "Big-Q4_0-00003-of-00003.gguf",
        "Big-Q4_0-00002-of-00003.gguf",
        "Big-Q4_0-00001-of-00003.gguf",
    ]


def test_pull_of_a_split_with_a_missing_part_downloads_nothing(paths: Paths) -> None:
    hub = _hub("Big-Q4_0-00001-of-00003.gguf", "Big-Q4_0-00003-of-00003.gguf")

    with pytest.raises(YyamaError, match="only 2 of the 3 parts"):
        pull_model(hub, paths, REPO)

    assert hub.downloads == []


def test_pull_keeps_the_subfolder_of_the_repository_path(paths: Paths) -> None:
    hub = _hub("Q6/Big-Q6_K-00001-of-00002.gguf", "Q6/Big-Q6_K-00002-of-00002.gguf")

    result = pull_model(hub, paths, f"{REPO}:Q6_K")

    assert result.model.file == "user/Smol-GGUF/Q6/Big-Q6_K-00001-of-00002.gguf"
    assert result.file_path.is_file()


def test_progress_reports_each_file_and_the_overall_bytes(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")
    reports: list[PullProgress] = []

    pull_model(hub, paths, f"{REPO}:Q4_K_M", on_progress=reports.append)

    assert {r.file_count for r in reports} == {2}
    assert {r.overall_total_bytes for r in reports} == {2 * SIZE}
    assert [r.file for r in reports if r.finished and r.file_index == 1] == ["mmproj-F16.gguf"]
    assert reports[0].done_bytes == 0
    assert reports[-1].overall_done_bytes == 2 * SIZE
    assert reports[-1].file_index == 2
    overall = [r.overall_done_bytes for r in reports]
    assert overall == sorted(overall)
    # More than one report per file: the callback comes during the transfer.
    assert len([r for r in reports if r.file_index == 1]) > 2


def test_cancel_keeps_the_partial_file_adds_no_record_and_the_next_pull_resumes(
    paths: Paths,
) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")
    hub.cancel_at_call = 3
    cancel = threading.Event()

    with pytest.raises(PullCancelledError):
        pull_model(hub, paths, f"{REPO}:Q4_K_M", cancel=cancel)

    folder = paths.models_dir / "user" / "Smol-GGUF"
    assert [p.name for p in folder.iterdir()] == ["Smol-Q4_K_M.gguf.fake.incomplete"]
    assert (folder / "Smol-Q4_K_M.gguf.fake.incomplete").stat().st_size == 2 * (SIZE // 4)
    assert list_models(paths) == []

    hub.cancel_at_call = None
    reports: list[PullProgress] = []
    result = pull_model(hub, paths, f"{REPO}:Q4_K_M", on_progress=reports.append)

    assert result.resumed_bytes == 2 * (SIZE // 4)
    assert result.downloaded_bytes == SIZE - 2 * (SIZE // 4)
    assert reports[0].done_bytes == reports[0].resumed_bytes == 2 * (SIZE // 4)
    assert [p.name for p in folder.iterdir()] == ["Smol-Q4_K_M.gguf"]
    assert get_model(paths, "smol-q4_k_m").model.size_bytes == SIZE


def test_a_cancel_that_is_set_before_the_start_downloads_nothing(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(PullCancelledError):
        pull_model(hub, paths, f"{REPO}:Q4_K_M", cancel=cancel)

    assert hub.downloads == []


def test_cancel_between_files_keeps_the_finished_projector_and_adds_no_record(
    paths: Paths,
) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")
    cancel = threading.Event()

    def stop_after_first_file(report: PullProgress) -> None:
        if report.file_index == 1 and report.finished:
            cancel.set()

    with pytest.raises(PullCancelledError):
        pull_model(hub, paths, f"{REPO}:Q4_K_M", on_progress=stop_after_first_file, cancel=cancel)

    assert list_models(paths) == []
    assert (paths.models_dir / "user" / "Smol-GGUF" / "mmproj-F16.gguf").is_file()
    # The second pull downloads the model only: the projector is complete.
    result = pull_model(hub, paths, f"{REPO}:Q4_K_M")
    assert hub.downloads[-1] == (REPO, "Smol-Q4_K_M.gguf")
    assert result.projector is not None


def test_a_second_pull_downloads_nothing_and_keeps_alias_and_source(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "mmproj-F16.gguf")
    pull_model(hub, paths, f"{REPO}:Q4_K_M", alias="mine")
    hub.downloads.clear()

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M")

    assert result.status == "exists"
    assert hub.downloads == []
    assert result.model.alias == "mine"
    assert result.model.mmproj == "smol-mmproj-f16"
    assert len(list_models(paths)) == 2


def test_pull_completes_the_record_of_a_file_that_was_copied_in(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")
    pull_model(hub, paths, f"{REPO}:Q4_K_M")

    def forget(current):  # noqa: ANN001, ANN202 - local helper of the test
        current.models = []
        return current

    open_stores(paths).models.update(forget)
    hub.downloads.clear()

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M")

    assert result.status == "exists"
    assert result.model.source is not None
    assert hub.downloads == []


def test_pull_refuses_a_local_file_with_another_size(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")
    pull_model(hub, paths, f"{REPO}:Q4_K_M")
    hub.repos[REPO] = [RepoFile("Smol-Q4_K_M.gguf", SIZE + 1)]

    with pytest.raises(YyamaError, match=f"has {SIZE} bytes, but {REPO} now has"):
        pull_model(hub, paths, f"{REPO}:Q4_K_M")


def test_pull_checks_the_alias_before_the_download(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf", "Smol-Q8_0.gguf")
    pull_model(hub, paths, f"{REPO}:Q4_K_M", alias="taken", no_mmproj=True)
    hub.downloads.clear()

    with pytest.raises(YyamaError, match="alias 'taken' is used by"):
        pull_model(hub, paths, f"{REPO}:Q8_0", alias="Taken")
    with pytest.raises(YyamaError, match="alias"):
        pull_model(hub, paths, f"{REPO}:Q8_0", alias="bad alias!")

    assert hub.downloads == []


def test_pull_refuses_a_download_that_does_not_fit_on_the_disk(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")

    with pytest.raises(YyamaError, match="Not enough free disk space"):
        pull_model(hub, paths, f"{REPO}:Q4_K_M", free_bytes=lambda _folder: SIZE - 1)

    assert hub.downloads == []


def test_the_disk_check_counts_the_partial_file_as_already_there(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")
    hub.cancel_at_call = 4
    with pytest.raises(PullCancelledError):
        pull_model(hub, paths, f"{REPO}:Q4_K_M")
    hub.cancel_at_call = None

    result = pull_model(hub, paths, f"{REPO}:Q4_K_M", free_bytes=lambda _folder: SIZE // 4)

    assert result.status == "downloaded"


def test_pull_refuses_a_bad_reference_and_a_repository_error(paths: Paths) -> None:
    hub = _hub("Smol-Q4_K_M.gguf")
    hub.errors["gone/repo"] = YyamaError("Hugging Face has no the file list of gone/repo.")

    with pytest.raises(YyamaError, match="not a model reference"):
        pull_model(hub, paths, "just-a-name")
    with pytest.raises(YyamaError, match="gone/repo"):
        pull_model(hub, paths, "gone/repo")


@pytest.mark.parametrize(
    "repo_path",
    ["../x.gguf", "a/../x.gguf", "a\\b.gguf", "C:x.gguf", "dir./x.gguf", "x.gguf ", "a//b.gguf"],
)
def test_local_model_path_refuses_an_unsafe_name(repo_path: str) -> None:
    with pytest.raises(YyamaError, match="not a safe file name"):
        local_model_path("user/repo", repo_path)


def test_local_model_path_joins_user_repo_and_path() -> None:
    assert local_model_path("user/repo", "Q6/m.gguf") == "user/repo/Q6/m.gguf"


def test_default_pull_alias_puts_the_repository_name_before_a_projector_name() -> None:
    assert default_pull_alias("u/Smol-GGUF", "mmproj-F16.gguf", []) == "smol-mmproj-f16"
    assert default_pull_alias("u/Smol-GGUF", "mmproj-F16.gguf", ["smol-mmproj-f16"]) == (
        "smol-mmproj-f16-2"
    )
    assert default_pull_alias("u/Smol-GGUF", "Smol-Q4_K_M.gguf", []) == "smol-q4_k_m"
