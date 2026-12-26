from datetime import UTC, datetime

import pytest
from textual.pilot import Pilot
from textual.widgets import Button, Checkbox, Input, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.core.schemas import Backend, Install, RunningServer
from yyama.installer.install import InstallResult
from yyama.tui.app import YyamaApp
from yyama.tui.screens.llama_cpp import (
    BackendSelect,
    InstallDialog,
    InstallsTable,
    LlamaCppScreen,
)
from yyama.tui.services.installs import InstallRequest, ReleaseInfo
from yyama.tui.widgets.action_bar import KeyButton
from yyama.tui.widgets.dialogs import ConfirmDialog

type Notices = list[tuple[str, str]]


def make_install(install_id: str = "b12774-cuda", backend: Backend = "cuda") -> Install:
    return Install(
        id=install_id,
        tag=install_id.split("-")[0],
        backend=backend,
        server_path="llama-server.exe",
        installed_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    )


def make_server(name: str = "inkling", install: str = "b12774-cuda") -> RunningServer:
    return RunningServer(
        name=name,
        model="smol",
        install=install,
        pid=4242,
        host="127.0.0.1",
        port=8080,
        started_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
    )


def make_release(tag: str = "b12800") -> ReleaseInfo:
    return ReleaseInfo(
        tag=tag,
        pointed_from=None,
        detected="cuda",
        reason="nvidia-smi found an NVIDIA GPU.",
        backends=("cuda", "vulkan", "cpu"),
        installed=("b12774-cuda",),
    )


def capture_notices(app: YyamaApp, monkeypatch: pytest.MonkeyPatch) -> Notices:
    """Record the notifications as (severity, message)."""
    shown: Notices = []

    def notify(message: str, *, severity: str = "information", **_: object) -> None:
        shown.append((severity, message))

    monkeypatch.setattr(app, "notify", notify)
    return shown


def rows(app: YyamaApp) -> list[list[str]]:
    table = app.screen.query_one(InstallsTable)
    return [[str(cell) for cell in table.get_row_at(i)] for i in range(table.row_count)]


def text_of(app: YyamaApp, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


async def open_tab(pilot: Pilot[None], app: YyamaApp, rows_expected: int | None = None) -> None:
    await pilot.press("5")
    assert isinstance(app.screen, LlamaCppScreen)
    if rows_expected is not None:
        screen = app.screen
        # The key changes the screen at once, but the screen composes its widgets in a later
        # step. On a machine under load the table is not there yet.
        await wait_until(pilot, lambda: bool(screen.query(InstallsTable)))
        table = screen.query_one(InstallsTable)
        await wait_until(pilot, lambda: table.row_count == rows_expected)


async def open_dialog(pilot: Pilot[None], app: YyamaApp) -> InstallDialog:
    await pilot.press("i")
    await wait_until(pilot, lambda: isinstance(app.screen, InstallDialog))
    dialog = app.screen
    assert isinstance(dialog, InstallDialog)
    install = dialog.query_one("#install", Button)
    await wait_until(pilot, lambda: not install.disabled)
    return dialog


def two_installs(fakes: FakeServices) -> None:
    fakes.installs.installs = [make_install("b12700-cpu", "cpu"), make_install()]
    fakes.installs.default_install = "b12774-cuda"


@pytest.mark.parametrize("size", [(120, 40), (80, 24)])
async def test_the_selected_install_is_below_the_list_at_every_width(
    run_tui: RunTui, fakes: FakeServices, size: tuple[int, int]
) -> None:
    two_installs(fakes)
    async with run_tui(size=size) as (app, pilot):
        await open_tab(pilot, app, 2)
        await wait_until(pilot, lambda: app.screen.query_one("#details-panel").region.height > 0)
        listing = app.screen.query_one("#installs-panel").region
        details = app.screen.query_one("#details-panel").region
        assert details.y >= listing.bottom
        assert details.width == listing.width


@pytest.mark.parametrize("size", [(120, 40), (80, 24)])
async def test_the_installs_are_listed_with_the_default_and_the_servers(
    run_tui: RunTui, fakes: FakeServices, size: tuple[int, int]
) -> None:
    two_installs(fakes)
    fakes.installs.servers = [make_server()]
    async with run_tui(size=size) as (app, pilot):
        await open_tab(pilot, app, 2)
        # The date column is in local time, so it is left out.
        assert [row[:4] + row[5:] for row in rows(app)] == [
            ["", "b12700-cpu", "b12700", "cpu", "-"],
            ["✓ yes", "b12774-cuda", "b12774", "cuda", "inkling :8080"],
        ]
        assert "2 installs" in text_of(app, "#summary")
        assert "default: b12774-cuda" in text_of(app, "#summary")
        # The details of the selected row: folder, program, and who uses it.
        await pilot.press("down")
        details = text_of(app, "#details")
        assert "b12774-cuda" in text_of(app, "#details-title")
        assert "Program: llama-server.exe" in details
        assert "inkling" in details
        # Every button of the action bar fits in the width of the screen.
        for button in app.screen.query(KeyButton):
            assert button.region.right <= size[0]


async def test_ascii_mode_marks_the_default_with_plus(run_tui: RunTui, fakes: FakeServices) -> None:
    two_installs(fakes)
    async with run_tui(ascii_mode=True) as (app, pilot):
        await open_tab(pilot, app, 2)
        assert rows(app)[1][0] == "+ yes"


async def test_the_empty_state_asks_for_the_first_install(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.installs.release_info = make_release()
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        screen = app.screen
        assert isinstance(screen, LlamaCppScreen)
        await wait_until(pilot, lambda: screen.query_one("#empty").display)
        assert not screen.query_one(InstallsTable).display
        assert "No llama.cpp is installed yet" in text_of(app, "#empty Static")
        # Install is the only action that applies. The others are shown and disabled.
        assert screen.check_action("install", ()) is True
        assert screen.check_action("make_default", ()) is None
        assert screen.check_action("remove", ()) is None
        # The call to action opens the install form.
        # The button was hidden a moment ago: wait for the layout, or the click misses it.
        button = screen.query_one("#empty-install", Button)
        await wait_until(pilot, lambda: button.region.height > 0)
        await pilot.pause()
        await pilot.click("#empty-install")
        await wait_until(pilot, lambda: isinstance(app.screen, InstallDialog))


async def test_a_read_error_is_shown_and_does_not_crash(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.installs.error = YyamaError("installs.json is not valid.")
    async with run_tui() as (app, pilot):
        shown = capture_notices(app, monkeypatch)
        await pilot.press("5")
        await wait_until(pilot, lambda: any(s == "error" for s, _ in shown))
        assert any("installs.json is not valid." in message for _, message in shown)


async def test_the_install_form_looks_up_and_names_the_detected_backend(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.installs.release_info = make_release()
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        dialog = await open_dialog(pilot, app)
        # An empty tag asks for the newest release.
        assert ("lookup_release", None) in fakes.installs.calls
        select = dialog.query_one(BackendSelect)
        assert [prompt for prompt, _ in select._options if prompt] == [  # pyright: ignore[reportPrivateUsage]
            "cuda (detected)",
            "vulkan",
            "cpu",
        ]
        assert select.value == "cuda"
        status = text_of(app, "#install-status")
        assert "Release b12800" in status
        assert "Detected backend: cuda" in status
        assert "'b12800-cuda'" in status
        # The lookup is not shown as an install in the screen behind the form.
        await pilot.press("escape")
        await wait_until(pilot, lambda: isinstance(app.screen, LlamaCppScreen))
        assert fakes.installs.calls.count(("lookup_release", None)) == 1
        assert not app.screen.query_one("#progress-panel").display


async def test_the_install_form_starts_the_right_job(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    fakes.installs.release_info = make_release("b12700")
    fakes.installs.install_result = InstallResult("installed", make_install("b12700-vulkan"), False)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        dialog = await open_dialog(pilot, app)
        # A typed tag is looked up again; Install waits for it.
        dialog.query_one("#tag", Input).focus()
        dialog.query_one("#tag", Input).value = "b12700"
        install = dialog.query_one("#install", Button)
        await wait_until(pilot, lambda: install.disabled)
        await pilot.press("enter")
        await wait_until(pilot, lambda: ("lookup_release", "b12700") in fakes.installs.calls)
        await wait_until(pilot, lambda: not install.disabled)
        dialog.query_one(BackendSelect).value = "vulkan"
        dialog.query_one("#force", Checkbox).value = True
        await pilot.click("#install")
        await wait_until(pilot, fakes.installs.started.is_set)
        assert ("install", InstallRequest(tag="b12700", backend="vulkan", force=True)) in (
            fakes.installs.calls
        )
        assert any("Installing 'b12700-vulkan'" in message for _, message in shown)


async def test_progress_shows_in_place_then_the_list_is_refreshed(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.installs.release_info = make_release()
    new = make_install("b12800-cuda")
    fakes.installs.install_result = InstallResult("installed", new, became_default=True)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 0)
        shown = capture_notices(app, monkeypatch)
        await open_dialog(pilot, app)
        await pilot.click("#install")
        await wait_until(pilot, fakes.installs.started.is_set)
        screen = app.screen
        assert isinstance(screen, LlamaCppScreen)
        panel = screen.query_one("#progress-panel")
        await wait_until(pilot, lambda: panel.display and "25%" in text_of(app, "#progress-head"))
        assert "Install b12800-cuda" in text_of(app, "#progress-head")
        assert text_of(app, "#progress-bar").count("█") > 0
        # One install at a time: the form does not open, and the key is disabled.
        assert screen.check_action("install", ()) is None
        assert screen.query_one("#empty-install", Button).disabled
        await pilot.press("i")
        assert isinstance(app.screen, LlamaCppScreen)
        # A direct call (nothing else disables the guard) refuses with a message.
        screen.action_install()
        assert any("One install at a time" in message for _, message in shown)
        # The install ends: the list is read again, and the notice says it is the default.
        fakes.installs.installs = [new]
        fakes.installs.default_install = "b12800-cuda"
        fakes.installs.release.set()
        await wait_until(pilot, lambda: not panel.display)
        await wait_until(pilot, lambda: len(rows(app)) == 1)
        assert rows(app)[0][1] == "b12800-cuda"
        assert any("It is the default install" in message for _, message in shown)


async def test_an_install_that_is_not_the_default_says_so(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    fakes.installs.release_info = make_release()
    fakes.installs.install_result = InstallResult(
        "installed", make_install("b12800-vulkan", "vulkan"), became_default=False
    )
    fakes.installs.release.set()
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        await open_dialog(pilot, app)
        await pilot.click("#install")
        await wait_until(pilot, lambda: any("did not change" in message for _, message in shown))


async def test_x_cancels_the_install_that_runs(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.installs.release_info = make_release()
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 0)
        shown = capture_notices(app, monkeypatch)
        await open_dialog(pilot, app)
        await pilot.click("#install")
        await wait_until(pilot, fakes.installs.started.is_set)
        assert app.transfers.busy
        await pilot.press("x")
        await wait_until(pilot, lambda: not app.transfers.busy)
        assert any("was cancelled" in message for _, message in shown)
        assert not app.screen.query_one("#progress-panel").display


async def test_a_failed_lookup_is_shown_in_the_form_and_blocks_install(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.installs.lookup_error = YyamaError("Could not reach GitHub.", "Check the network.")
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        await pilot.press("i")
        await wait_until(pilot, lambda: isinstance(app.screen, InstallDialog))
        await wait_until(
            pilot, lambda: "Could not reach GitHub." in text_of(app, "#install-status")
        )
        assert "Check the network." in text_of(app, "#install-status")
        assert app.screen.query_one("#install", Button).disabled
        assert not app.screen.query_one("#lookup", Button).disabled
        await pilot.press("escape")
        assert not app.transfers.busy


async def test_set_default_changes_the_default_and_the_button_follows(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        screen = app.screen
        assert isinstance(screen, LlamaCppScreen)
        await pilot.press("up")
        await wait_until(pilot, lambda: screen.check_action("make_default", ()) is True)
        await pilot.press("f")
        await wait_until(pilot, lambda: ("set_default", "b12700-cpu") in fakes.installs.calls)
        await wait_until(pilot, lambda: rows(app)[0][0] == "✓ yes")
        assert rows(app)[1][0] == ""
        assert any("'b12700-cpu' is the default install" in message for _, message in shown)
        # The selected install is the default now: the action does not apply.
        assert screen.check_action("make_default", ()) is None


async def test_remove_asks_first_and_the_default_answer_keeps_the_install(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    two_installs(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        await pilot.press("down", "d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        dialog = app.screen
        assert dialog.focused is not None
        assert dialog.focused.id == "no"
        body = " ".join(str(widget.render()) for widget in dialog.query(Static))
        assert "b12774-cuda" in body
        assert "installs" in body  # the folder that is deleted
        assert "default" in body
        await pilot.press("enter")
        await wait_until(pilot, lambda: isinstance(app.screen, LlamaCppScreen))
        assert all(name != "remove" for name, _ in fakes.installs.calls)
        assert len(rows(app)) == 2


async def test_remove_confirmed_removes_and_reads_the_list_again(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        await pilot.press("d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("y")
        await wait_until(pilot, lambda: ("remove", "b12700-cpu") in fakes.installs.calls)
        await wait_until(pilot, lambda: len(rows(app)) == 1)
        assert any("Removed the llama.cpp install" in message for _, message in shown)
        # The first row was selected, so `b12700-cpu` went; the default is untouched.
        assert fakes.installs.default_install == "b12774-cuda"


async def test_remove_of_the_default_says_that_no_default_is_set(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        await pilot.press("down", "d")
        await wait_until(pilot, lambda: isinstance(app.screen, ConfirmDialog))
        await pilot.press("y")
        await wait_until(pilot, lambda: any("No default install is set" in m for _, m in shown))
        await wait_until(pilot, lambda: "default: none" in text_of(app, "#summary"))


async def test_remove_is_refused_while_a_live_server_uses_the_install(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_installs(fakes)
    fakes.installs.servers = [make_server()]
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 2)
        shown = capture_notices(app, monkeypatch)
        await pilot.press("down", "d")
        await wait_until(pilot, lambda: any(severity == "error" for severity, _ in shown))
        assert any("used by a running server: inkling" in message for _, message in shown)
        # No question, and nothing was removed.
        assert isinstance(app.screen, LlamaCppScreen)
        assert ("remove", "b12774-cuda") not in fakes.installs.calls
        assert len(rows(app)) == 2


async def test_the_screen_reads_the_installs_again_when_it_is_shown(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app, 0)
        fakes.installs.installs = [make_install()]
        await pilot.press("1")
        await pilot.press("5")
        await wait_until(pilot, lambda: len(rows(app)) == 1)
