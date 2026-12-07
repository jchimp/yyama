"""Tests of the Hugging Face tab, with the fake hub: no network."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable, Input, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.core.schemas import ModelFile
from yyama.hf.files import RepoEntry
from yyama.hf.model import RepoFile, SearchHit
from yyama.hf.pull import PullResult
from yyama.tui.app import YyamaApp
from yyama.tui.screens.hugging_face import (
    FILE_COLUMNS,
    RESULT_COLUMNS,
    HuggingFaceScreen,
    fit_columns,
    fit_to_content,
    format_count,
)
from yyama.tui.screens.profiles import NewProfileTask
from yyama.tui.services.hub import PullRequest

REPO = "bartowski/SmolLM2-135M-Instruct-GGUF"
NOW = datetime(2026, 1, 2, tzinfo=UTC)


def hit(repo: str = REPO, *, gated: bool = False) -> SearchHit:
    return SearchHit(repo=repo, downloads=12_345, likes=7, last_modified=NOW, gated=gated)


def entry(
    name: str,
    quant: str | None,
    size: int = 100 * 1024 * 1024,
    *,
    parts: int = 1,
    present: int | None = None,
    mmproj: bool = False,
) -> RepoEntry:
    shown = parts if present is None else present
    files = tuple(RepoFile(path=f"{name}-{n}", size_bytes=size // parts) for n in range(shown))
    return RepoEntry(
        file=name,
        quant=quant,
        size_bytes=size,
        parts=files,
        part_count=parts,
        mmproj=mmproj,
    )


def pull_result(alias: str = "smollm2-135m-instruct-q4-k-s") -> PullResult:
    model = ModelFile(alias=alias, file=f"{REPO}/m.gguf", size_bytes=97 * 1024 * 1024, added_at=NOW)
    return PullResult(
        status="downloaded",
        model=model,
        entry=entry("m.gguf", "Q4_K_S"),
        file_path=Path("m.gguf"),
        projector=None,
        downloaded_bytes=0,
        resumed_bytes=0,
        warnings=(),
    )


def set_repo(fakes: FakeServices) -> None:
    fakes.hub.hits = [hit(), hit("other/Repo-GGUF", gated=True)]
    fakes.hub.repos[REPO] = [
        entry("SmolLM2-135M-Instruct-Q4_K_S.gguf", "Q4_K_S"),
        entry("SmolLM2-135M-Instruct-Q8_0.gguf", "Q8_0", 150 * 1024 * 1024),
        entry("mmproj-F16.gguf", "F16", mmproj=True),
        entry("Split-Q4_K_M-00001-of-00003.gguf", "Q4_K_M", parts=3, present=2),
    ]
    fakes.hub.aliases["SmolLM2-135M-Instruct-Q4_K_S.gguf"] = "smollm2-135m-instruct-q4-k-s"


def record_notices(app: YyamaApp, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the text of each notification: the toast widgets are not easy to read."""
    shown: list[str] = []

    def notify(
        message: str, *, title: str = "", severity: str = "information", **_: object
    ) -> None:
        shown.append(f"{severity}: {message}")

    monkeypatch.setattr(app, "notify", notify)
    return shown


def screen_of(app: YyamaApp) -> HuggingFaceScreen:
    assert isinstance(app.screen, HuggingFaceScreen)
    return app.screen


def table(app: YyamaApp, name: str) -> DataTable[object]:
    return app.screen.query_one(f"#{name}", DataTable)


def cells(app: YyamaApp, name: str, row: int) -> list[str]:
    return [str(cell) for cell in table(app, name).get_row_at(row)]


async def search(app: YyamaApp, pilot: Pilot[None], text: str = "smollm2 135m") -> None:
    box = app.screen.query_one("#search", Input)
    box.value = text
    box.focus()
    await pilot.press("enter")


async def open_tab(app: YyamaApp, pilot: Pilot[None]) -> None:
    await pilot.press("2")
    assert isinstance(app.screen, HuggingFaceScreen)


async def test_search_runs_on_enter_and_shows_the_results(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        assert ("search", "smollm2 135m") not in fakes.hub.calls
        await search(app, pilot)
        # The table is drawn once before its width is known and again when it is: wait for
        # the second one, which has every column.
        await wait_until(
            pilot,
            lambda: table(app, "results").row_count == 2 and "gated" in cells(app, "results", 1),
        )
        assert ("search", "smollm2 135m") in fakes.hub.calls
        first = cells(app, "results", 0)
        assert first[0].startswith("bartowski/SmolLM2")
        assert "12.3k" in first
        assert "2026-01-02" in first
        assert "gated" in cells(app, "results", 1)


async def test_typing_does_not_search(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        app.screen.query_one("#search", Input).focus()
        await pilot.press(*"smol")
        await pilot.pause(0.1)
        assert not fakes.hub.calls


async def test_an_empty_result_says_what_to_do(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        note = app.screen.query_one("#results-note", Static)
        assert "press Enter" in str(note.render())
        await search(app, pilot, "zzzz")
        await wait_until(pilot, lambda: "No GGUF repository" in str(note.render()))
        assert "Try fewer words" in str(note.render())
        assert not table(app, "results").display


async def test_open_a_repository_shows_its_files(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    fakes.hub.local[REPO] = {"SmolLM2-135M-Instruct-Q8_0.gguf": "smol-q8"}
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        assert ("repo_files", REPO) in fakes.hub.calls
        q4, q8, projector, split = (cells(app, "files", n) for n in range(4))
        assert q4[0] == "Q4_K_S"
        assert q4[1] == "100 MiB"
        assert "local" in " ".join(q8)
        assert "local" not in " ".join(q4)
        assert "projector" in " ".join(projector)
        assert split[2] == "3"
        assert "2/3 parts" in " ".join(split)
        assert screen_of(app).has_class("-detail")


async def test_a_failed_repository_shows_the_error_with_its_hint(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        notices = record_notices(app, monkeypatch)
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        fakes.hub.error = YyamaError("Hugging Face refused the request.", "Set HF_TOKEN.")
        await pilot.press("enter")
        await wait_until(pilot, lambda: bool(notices))
        assert notices[0].startswith("error: Hugging Face refused the request.")
        assert "Set HF_TOKEN." in notices[0]
        assert "could not be read" in str(app.screen.query_one("#files-note", Static).render())


async def test_a_failed_search_shows_the_error_with_its_hint(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.hub.error = YyamaError("No network.", "Check the connection.")
    async with run_tui() as (app, pilot):
        notices = record_notices(app, monkeypatch)
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: bool(notices))
        assert "Check the connection." in notices[0]
        assert "search failed" in str(app.screen.query_one("#results-note", Static).render())


async def test_enter_on_a_file_starts_a_pull_with_the_alias_of_the_file(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        notices = record_notices(app, monkeypatch)
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        await pilot.press("enter")
        await wait_until(pilot, fakes.hub.started.is_set)
        request = next(arg for name, arg in fakes.hub.calls if name == "pull")
        assert request == PullRequest(
            ref=REPO, alias="smollm2-135m-instruct-q4-k-s", file="SmolLM2-135M-Instruct-Q4_K_S.gguf"
        )
        active = app.transfers.active("pull")
        assert active is not None
        assert active.label == "smollm2-135m-instruct-q4-k-s"
        status = app.screen.query_one("#pull-status", Static)
        await wait_until(pilot, lambda: "25%" in str(status.render()))
        # A second pull is refused, and the message says why.
        await pilot.press("down", "enter")
        await wait_until(pilot, lambda: any("One pull at a time" in n for n in notices))
        assert len([c for c in fakes.hub.calls if c[0] == "pull"]) == 1


async def test_a_finished_pull_offers_a_new_profile(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_repo(fakes)
    fakes.hub.pull_result = pull_result()
    async with run_tui() as (app, pilot):
        sent: list[tuple[str, object]] = []
        await open_tab(app, pilot)
        monkeypatch.setattr(app.navigation, "go", lambda tab, task=None: sent.append((tab, task)))
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        await pilot.press("enter")
        await wait_until(pilot, fakes.hub.started.is_set)
        assert app.screen.check_action("new_profile", ()) is None
        fakes.hub.local[REPO] = {
            "SmolLM2-135M-Instruct-Q4_K_S.gguf": "smollm2-135m-instruct-q4-k-s"
        }
        fakes.hub.release.set()
        status = app.screen.query_one("#pull-status", Static)
        await wait_until(
            pilot, lambda: "Pulled 'smollm2-135m-instruct-q4-k-s'" in str(status.render())
        )
        assert "Press n" in str(status.render())
        # The file is marked local without a new search.
        await wait_until(pilot, lambda: "local" in " ".join(cells(app, "files", 0)))
        await pilot.press("n")
        assert sent == [("profiles", NewProfileTask(model="smollm2-135m-instruct-q4-k-s"))]


async def test_a_failed_pull_shows_the_hint_in_place(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        fakes.hub.error = YyamaError("The repository is gated.", "Accept the terms first.")
        fakes.hub.release.set()
        await pilot.press("enter")
        status = app.screen.query_one("#pull-status", Static)
        await wait_until(pilot, lambda: "Failed" in str(status.render()))
        assert "Accept the terms first." in str(status.render())


async def test_a_file_with_missing_parts_is_not_pulled(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        notices = record_notices(app, monkeypatch)
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        await pilot.press("down", "down", "down", "enter")
        await wait_until(pilot, lambda: bool(notices))
        assert "2 of its 3 parts" in notices[0]
        assert not any(call[0] == "pull" for call in fakes.hub.calls)


async def test_the_narrow_layout_drills_in_and_back(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    async with run_tui(size=(80, 24)) as (app, pilot):
        await open_tab(app, pilot)
        screen = screen_of(app)
        assert screen.has_class("-narrow")
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        assert app.screen.query_one("#results-panel").display
        assert not app.screen.query_one("#files-panel").display
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        assert app.screen.query_one("#files-panel").display
        assert not app.screen.query_one("#results-panel").display
        await pilot.press("escape")
        assert app.screen.query_one("#results-panel").display
        assert not app.screen.query_one("#files-panel").display
        assert table(app, "results").has_focus


async def test_the_wide_layout_shows_both_panels(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    async with run_tui(size=(120, 40)) as (app, pilot):
        await open_tab(app, pilot)
        assert screen_of(app).has_class("-wide")
        assert app.screen.query_one("#results-panel").display
        assert app.screen.query_one("#files-panel").display


async def test_slash_focuses_the_search_field(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        assert table(app, "results").has_focus
        await pilot.press("slash")
        assert app.screen.query_one("#search", Input).has_focus


async def test_the_search_field_has_the_focus_when_the_tab_opens(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        assert app.screen.query_one("#search", Input).has_focus
        # `q` goes into the field; it does not quit.
        await pilot.press("q", "w")
        assert app.screen.query_one("#search", Input).value == "qw"
        assert app.is_running


async def test_a_letter_typed_in_the_results_starts_a_new_search(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        assert table(app, "results").has_focus
        await pilot.press("w", "e")
        box = app.screen.query_one("#search", Input)
        assert box.has_focus
        assert box.value == "we"


async def test_a_bound_letter_in_the_results_keeps_its_binding(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    set_repo(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("o")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        assert not app.screen.query_one("#search", Input).has_focus


async def test_ascii_mode_uses_no_unicode_glyph(run_tui: RunTui, fakes: FakeServices) -> None:
    set_repo(fakes)
    fakes.hub.local[REPO] = {"SmolLM2-135M-Instruct-Q8_0.gguf": "smol-q8"}
    async with run_tui(size=(80, 24), ascii_mode=True) as (app, pilot):
        await open_tab(app, pilot)
        await search(app, pilot)
        await wait_until(pilot, lambda: table(app, "results").row_count == 2)
        await pilot.press("enter")
        await wait_until(pilot, lambda: table(app, "files").row_count == 4)
        assert "+ local" in " ".join(cells(app, "files", 1))


def test_fit_columns_drops_the_least_important_column_first() -> None:
    wide = fit_columns(RESULT_COLUMNS, 110)
    assert [c.label for c in wide] == ["Repository", "Downloads", "Likes", "Updated", "Gated"]
    narrow = fit_columns(RESULT_COLUMNS, 45)
    assert [c.label for c in narrow][:2] == ["Repository", "Downloads"]
    assert "Updated" not in [c.label for c in narrow]
    files = fit_columns(FILE_COLUMNS, 40)
    assert [c.label for c in files] == ["Quant", "Size", "Parts", "State"]
    assert [c.label for c in fit_columns(FILE_COLUMNS, 90)][-1] == "File"


def test_fit_to_content_shrinks_fixed_columns_and_hides_empty_ones() -> None:
    rows = [
        {
            "Repository": "a/b",
            "Downloads": "1.2k",
            "Likes": "3",
            "Updated": "2024-10-31",
            "Gated": "",
        },
        {
            "Repository": "c/d",
            "Downloads": "812",
            "Likes": "10",
            "Updated": "2024-11-01",
            "Gated": "",
        },
    ]
    fitted = fit_to_content(RESULT_COLUMNS, rows)
    # No row is gated: the column goes, and its room is the name's.
    assert [c.label for c in fitted] == ["Repository", "Downloads", "Likes", "Updated"]
    widths = {c.label: c.width for c in fitted}
    # A header can be wider than the values; a value never gets less than the header.
    assert widths == {"Repository": None, "Downloads": 9, "Likes": 5, "Updated": 10}
    rows[1]["Gated"] = "gated"
    assert [c.label for c in fit_to_content(RESULT_COLUMNS, rows)][-1] == "Gated"
    # Fewer rows than columns can show: no rows at all keeps the header widths.
    assert [c.label for c in fit_to_content(RESULT_COLUMNS, [])] == [
        "Repository",
        "Downloads",
        "Likes",
        "Updated",
    ]


def test_format_count() -> None:
    assert [format_count(n) for n in (7, 1_500, 2_300_000)] == ["7", "1.5k", "2.3M"]


async def test_the_tab_keys_work_again_after_escape_leaves_the_search_field(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(app, pilot)
        assert app.screen.query_one("#search", Input).has_focus
        await pilot.press("3")
        assert app.screen.query_one("#search", Input).value == "3"
        await pilot.press("escape", "3")
        assert app.current_mode == "files"
