"""Tests of the Files tab, run headless with the fake services."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from rich.text import Text
from textual.pilot import Pilot
from textual.widgets import Button, DataTable, Input, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.core.schemas import ModelFile, ModelSource
from yyama.files.records import ModelEntry
from yyama.files.usage import FileUsage, FileUser
from yyama.tui.app import YyamaApp
from yyama.tui.screens.base import NARROW, WIDE
from yyama.tui.screens.files import FIELD_LABELS, FilesScreen, details_fields, field_id
from yyama.tui.screens.profiles import NewProfileTask, ProfilesScreen
from yyama.tui.widgets.action_bar import KeyButton
from yyama.tui.widgets.dialogs import ConfirmDialog, TextInputDialog

FOLDER = Path("C:/models")


def make_entry(
    alias: str,
    *,
    size: int = 4 * 1024**3,
    missing: bool = False,
    kind: str = "model",
    repo: str | None = None,
    quant: str | None = "Q4_K_M",
) -> ModelEntry:
    file = f"{alias}.gguf"
    model = ModelFile(
        alias=alias,
        file=file,
        size_bytes=size,
        added_at=datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
        kind="mmproj" if kind == "projector" else "model",
        source=ModelSource(repo=repo, filename=file) if repo else None,
        display_name=f"{alias} name",
        architecture="llama",
        context_length=8192,
        block_count=32,
        quantization=quant,
    )
    return ModelEntry(model, FOLDER / file, "file missing" if missing else "ok")


@pytest.fixture
def notices(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The notifications of the app as (severity, message)."""
    sent: list[tuple[str, str]] = []

    def notify(self: YyamaApp, message: str, *, severity: str = "information", **_: object) -> None:
        sent.append((severity, message))

    monkeypatch.setattr(YyamaApp, "notify", notify)
    return sent


def files_screen(app: YyamaApp) -> FilesScreen:
    screen = app.screen
    assert isinstance(screen, FilesScreen)
    return screen


def text_of(app: YyamaApp, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


def details(app: YyamaApp) -> dict[str, str]:
    """The visible rows of the details panel."""
    return {
        label: str(app.screen.query_one(f"#value-{field_id(label)}", Static).render())
        for label in FIELD_LABELS
        if app.screen.query_one(f"#value-{field_id(label)}", Static).display
    }


def aliases(app: YyamaApp) -> list[str]:
    return [entry.model.alias for entry in files_screen(app)._entries]  # pyright: ignore[reportPrivateUsage]


async def open_files(pilot: Pilot[None], app: YyamaApp, rows: int) -> DataTable[Text]:
    await pilot.press("3")
    await wait_until(pilot, lambda: app.screen.query_one(DataTable).row_count == rows)
    return app.screen.query_one(DataTable)


async def test_the_list_shows_one_row_per_file_with_a_status_word(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.folder = FOLDER
    fakes.files.entries = [
        make_entry("big", repo="user/repo"),
        make_entry("gone", missing=True),
        make_entry("vision", kind="projector"),
    ]
    async with run_tui() as (app, pilot):
        table = await open_files(pilot, app, 3)
        header = [str(column.label) for column in table.columns.values()]
        assert header[0] == "Alias"
        assert {"Size", "Quant", "Source", "Status"} <= set(header)
        rows = [
            dict(zip(header, (str(cell) for cell in table.get_row_at(i)), strict=True))
            for i in range(3)
        ]
        assert rows[0]["Alias"] == "big"
        assert rows[0]["Size"] == "4.00 GiB"
        assert rows[0]["Quant"] == "Q4_K_M"
        assert rows[0]["Source"] == "user/repo"
        assert rows[0]["Status"] == "✓ ok"
        assert rows[1]["Status"] == "✗ file missing"
        assert rows[1]["Source"] == "local"
        # The columns keep their order; Kind is the one that goes when the table is narrow.
        assert header.index("Size") < header.index("Quant") < header.index("Status")
        assert "3 files" in text_of(app, "#summary")
        assert ("scan", None) in fakes.files.calls


async def test_ascii_mode_uses_ascii_symbols(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("a"), make_entry("b", missing=True)]
    async with run_tui(ascii_mode=True) as (app, pilot):
        table = await open_files(pilot, app, 2)
        assert str(table.get_row_at(0)[-1]) == "+ ok"
        assert str(table.get_row_at(1)[-1]) == "! file missing"
        assert files_screen(app).has_class("-ascii")


async def test_the_empty_state_names_both_ways_and_the_folder(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.folder = FOLDER
    async with run_tui() as (app, pilot):
        await pilot.press("3")
        await wait_until(pilot, lambda: app.screen.query_one("#empty").display)
        text = text_of(app, "#empty")
        assert "Hugging Face" in text
        assert "Copy a .gguf file" in text
        assert str(FOLDER) in text
        assert not app.screen.query_one(DataTable).display
        screen = files_screen(app)
        assert screen.check_action("rename", ()) is None
        assert screen.check_action("remove", ()) is None
        assert screen.check_action("new_profile", ()) is None
        assert screen.check_action("rescan", ()) is True


async def test_the_details_follow_the_cursor(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("alpha", repo="user/repo"), make_entry("beta")]
    fakes.files.usage_of = {
        "beta": FileUsage(
            (FileUser("profile", "fast", "model"), FileUser("server", "s", "mmproj", 7)), ()
        )
    }
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 2)
        await wait_until(pilot, lambda: details(app).get("Used by") == "nothing")
        first = details(app)
        assert first["Source"] == "user/repo (alpha.gguf)"
        assert first["Path"] == str(FOLDER / "alpha.gguf")
        assert first["Layers"] == "32"
        assert "Status" not in first
        assert first["Added"].startswith("2026-01-")
        await pilot.press("down")
        await wait_until(pilot, lambda: "profile 'fast' (model)" in details(app)["Used by"])
        second = details(app)
        assert "server 's' (mmproj, PID 7)" in second["Used by"]
        assert second["Source"] == "local"
        assert app.screen.query_one("#details").border_title == "Details: beta"


async def test_a_missing_file_says_so_in_the_details(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("gone", missing=True)]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        assert "file missing" in details(app)["Status"]
        assert files_screen(app).check_action("new_profile", ()) is None


async def test_rename_changes_the_alias_and_warns_about_profiles(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("old"), make_entry("other")]
    fakes.files.usage_of = {"old": FileUsage((FileUser("profile", "fast", "model"),), ())}
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 2)
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, TextInputDialog)
        assert app.screen.query_one(Input).value == "old"
        await pilot.press(*"new", "enter")
        await wait_until(pilot, lambda: ("rename", ("old", "new")) in fakes.files.calls)
        await wait_until(pilot, lambda: "new" in aliases(app))
        assert ("information", "Renamed 'old' to 'new'.") in notices
        warnings = [m for s, m in notices if s == "warning"]
        assert len(warnings) == 1
        assert "profile 'fast' (model) still names 'old'." in warnings[0]
        assert "Profiles were not changed." in warnings[0]
        # The renamed file stays selected.
        await wait_until(
            pilot, lambda: app.screen.query_one("#details").border_title == "Details: new"
        )


async def test_rename_refuses_an_invalid_alias_in_the_dialog(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [make_entry("old"), make_entry("Other")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 2)
        await pilot.press("r")
        await pilot.pause()
        for keys, expected in [
            (["b", "a", "d", "space", "n"], "not a valid alias"),
            (list("other"), "Another file has the alias"),
            (list("old"), "alias the file has now"),
        ]:
            app.screen.query_one(Input).value = ""
            await pilot.press(*keys, "enter")
            await pilot.pause()
            assert isinstance(app.screen, TextInputDialog)
            assert expected in str(app.screen.query_one(".dialog--error", Static).render())
        assert not [c for c in fakes.files.calls if c[0] == "rename"]


async def test_rename_cancelled_changes_nothing(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("old")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, FilesScreen)
        assert not [c for c in fakes.files.calls if c[0] == "rename"]


async def test_a_rename_that_the_feature_refuses_reopens_the_dialog_with_the_text(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("old")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        fakes.files.error = YyamaError("The disk is read-only.")
        await pilot.press("r")
        await pilot.pause()
        await pilot.press(*"new", "enter")
        await wait_until(pilot, lambda: isinstance(app.screen, TextInputDialog) and bool(notices))
        assert app.screen.query_one(Input).value == "new"
        assert ("error", "The disk is read-only.") in notices


async def test_remove_asks_first_with_files_and_total_and_cancel_is_the_default(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [make_entry("a", size=2 * 1024**3), make_entry("b")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 2)
        await pilot.press("d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        dialog = app.screen
        detail = str(dialog.query_one(".dialog--detail", Static).render())
        assert str(FOLDER / "a.gguf") in detail
        assert "2.00 GiB" in detail
        assert "Total: 1 file, 2.00 GiB." in detail
        assert dialog.focused is not None
        assert dialog.focused.id == "no"
        assert str(dialog.query_one("#yes", Button).label) == "[y] Remove"
        # Enter on the default button cancels.
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, FilesScreen)
        assert not [c for c in fakes.files.calls if c[0] == "remove"]
        assert aliases(app) == ["a", "b"]


async def test_remove_confirmed_deletes_and_reads_the_list_again(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("a"), make_entry("b")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 2)
        await pilot.press("d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("y")
        await wait_until(pilot, lambda: app.screen.query_one(DataTable).row_count == 1)
        assert ("remove", "a") in fakes.files.calls
        assert aliases(app) == ["b"]
        assert ("information", "Removed 'a'.") in notices


async def test_remove_is_refused_with_the_users_when_the_file_is_in_use(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("a")]
    fakes.files.usage_of = {"a": FileUsage((FileUser("profile", "fast", "model"),), ())}
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        await pilot.press("d")
        await wait_until(pilot, lambda: bool(notices))
        assert isinstance(app.screen, FilesScreen)
        assert notices[-1][0] == "error"
        assert "profile 'fast' (model)" in notices[-1][1]
        assert not [c for c in fakes.files.calls if c[0] == "remove"]
        # The action is usable again.
        assert files_screen(app).check_action("remove", ()) is True


async def test_a_record_with_a_missing_file_is_removed_without_a_file_delete(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [make_entry("gone", missing=True)]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        await pilot.press("d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        detail = str(app.screen.query_one(".dialog--detail", Static).render())
        assert "Only the record is removed" in detail
        await pilot.press("y")
        await wait_until(pilot, lambda: app.screen.query_one("#empty").display)
        assert fakes.files.entries == []


async def test_refresh_finds_a_new_file_and_says_so(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("a")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        fakes.files.found_by_scan = [make_entry("fresh")]
        await pilot.press("u")
        await wait_until(pilot, lambda: app.screen.query_one(DataTable).row_count == 2)
        assert (
            "information",
            "Found 1 new file in the models folder: 'fresh'.",
        ) in notices


async def test_refresh_without_news_says_so_and_warnings_are_shown(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.entries = [make_entry("a")]
    fakes.files.scan_warnings = ("x.gguf has 1 of 2 parts.",)
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        await pilot.press("u")
        await wait_until(pilot, lambda: any("No new files" in m for _, m in notices))
        assert any(s == "warning" and "1 of 2 parts" in m for s, m in notices)


async def test_a_failed_read_is_shown_and_the_screen_stays_usable(
    run_tui: RunTui, fakes: FakeServices, notices: list[tuple[str, str]]
) -> None:
    fakes.files.error = YyamaError("models.json is not valid.")
    async with run_tui() as (app, pilot):
        await pilot.press("3")
        await wait_until(pilot, lambda: bool(notices))
        assert notices[0][0] == "error"
        assert "could not be read" in text_of(app, "#summary")
        fakes.files.error = None
        fakes.files.entries = [make_entry("a")]
        await pilot.press("u")
        await wait_until(pilot, lambda: app.screen.query_one(DataTable).row_count == 1)


async def test_new_profile_goes_to_the_profiles_tab_with_the_model(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[object] = []
    monkeypatch.setattr(ProfilesScreen, "on_task", lambda self, task: received.append(task))
    fakes.files.entries = [make_entry("a")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        await pilot.press("p")
        await pilot.pause()
        assert app.current_mode == "profiles"
        assert received == [NewProfileTask(model="a")]


async def test_a_projector_cannot_start_a_profile(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("vision", kind="projector")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        assert files_screen(app).check_action("new_profile", ()) is None
        await pilot.press("p")
        await pilot.pause()
        assert app.current_mode == "files"


async def test_every_action_has_a_button_that_follows_the_selection(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press("3")
        await wait_until(pilot, lambda: app.screen.query_one("#empty").display)
        buttons = {b.binding.action: b for b in app.screen.query(KeyButton)}
        assert set(buttons) == {"rename", "remove", "new_profile", "rescan"}
        assert buttons["rename"].disabled
        assert not buttons["rescan"].disabled
        fakes.files.entries = [make_entry("a")]
        await pilot.press("u")
        await wait_until(pilot, lambda: not buttons["rename"].disabled)
        assert not buttons["remove"].disabled
        assert not buttons["new_profile"].disabled


async def test_narrow_layout_drops_columns_and_puts_the_details_below(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [
        make_entry("qwen3-coder-30b-a3b", repo="unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF"),
        make_entry("b", missing=True),
    ]
    async with run_tui(size=(80, 24)) as (app, pilot):
        table = await open_files(pilot, app, 2)
        # The rows can be there before the first layout: wait for the regions to exist.
        await wait_until(pilot, lambda: app.screen.query_one("#details").region.height > 0)
        assert app.screen.has_class(NARROW)
        header = [str(c.label) for c in table.columns.values()]
        assert {"Alias", "Size", "Status"} <= set(header)
        assert not {"Arch", "Source", "Context"} & set(header)
        # The table has no horizontal scroll: every shown column fits.
        assert table.virtual_size.width <= table.size.width
        panels = app.screen.query_one("#files-panel").region
        details = app.screen.query_one("#details").region
        assert details.y >= panels.bottom
        assert details.height >= 8
        assert details.width == panels.width


async def test_wide_layout_puts_the_details_below_and_two_fields_to_a_row(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [make_entry("a")]
    async with run_tui(size=(120, 40)) as (app, pilot):
        await open_files(pilot, app, 1)
        assert app.screen.has_class(WIDE)
        # The rows can be there before the first layout: wait for the regions to exist.
        await wait_until(pilot, lambda: app.screen.query_one("#details").region.width > 0)
        panels = app.screen.query_one("#files-panel").region
        details = app.screen.query_one("#details").region
        assert details.y >= panels.bottom
        assert details.width == panels.width
        # Size and Kind share a row; Path has a row of its own.
        size = app.screen.query_one("#label-size").region
        kind = app.screen.query_one("#label-kind").region
        assert kind.y == size.y
        assert kind.x > size.x
        path = app.screen.query_one("#value-path").region
        assert path.right > kind.x


async def test_columns_follow_a_resize(run_tui: RunTui, fakes: FakeServices) -> None:
    fakes.files.entries = [make_entry("a", repo="bartowski/SmolLM2-135M-Instruct-GGUF")]
    async with run_tui(size=(120, 40)) as (app, pilot):
        table = await open_files(pilot, app, 1)
        wide = len(table.columns)
        await pilot.resize_terminal(60, 24)
        await wait_until(pilot, lambda: len(app.screen.query_one(DataTable).columns) < wide)


async def test_a_new_file_from_a_pull_is_listed_when_the_transfer_ends(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.files.entries = [make_entry("a")]
    async with run_tui() as (app, pilot):
        await open_files(pilot, app, 1)
        fakes.files.entries.append(make_entry("pulled"))
        app.transfers.finished.publish(object())  # pyright: ignore[reportArgumentType]
        await wait_until(pilot, lambda: app.screen.query_one(DataTable).row_count == 2)


def test_details_text_marks_a_failed_usage_check() -> None:
    fields = details_fields(make_entry("a"), None, "state.json is not valid.")
    assert fields["Used by"] == "could not check: state.json is not valid."


async def test_the_details_rows_have_no_empty_lines_between_them(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    # A long path and a long source: a value that needs more room must not make its row higher.
    fakes.files.entries = [make_entry("smol", repo="bartowski/SmolLM2-135M-Instruct-GGUF")]
    async with run_tui(size=(120, 40)) as (app, pilot):
        await pilot.press("3")
        await wait_until(pilot, lambda: details(app)["Used by"] == "nothing")
        screen = files_screen(app)
        shown = [
            label for label in FIELD_LABELS if screen.query_one(f"#label-{field_id(label)}").display
        ]
        tops = sorted({screen.query_one(f"#label-{field_id(label)}").region.y for label in shown})
        # Path, Source, Used by, four rows of two fields, Projector: one line each.
        assert len(tops) == 8
        assert tops == list(range(tops[0], tops[0] + 8))
        # A full row has its value next to its label, to the right edge of the panel.
        path = screen.query_one("#value-path").region
        assert path.y == tops[0]
        assert path.width > 90
