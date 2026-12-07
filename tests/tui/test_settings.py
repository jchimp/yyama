import pytest
from textual.pilot import Pilot
from textual.widgets import Button, Input, Static

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from tests.tui.test_llama_cpp import Notices, capture_notices, make_install, make_release
from yyama.core.errors import YyamaError
from yyama.installer.install import InstallResult
from yyama.tui.app import YyamaApp
from yyama.tui.screens.settings import NOT_SET, ChoiceSelect, SettingsScreen
from yyama.tui.services.installs import InstallRequest
from yyama.tui.transfers import TransferJob
from yyama.tui.widgets.action_bar import KeyButton


def text_of(app: YyamaApp, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


def field(app: YyamaApp, key: str) -> Input:
    return app.screen.query_one(f"#field-{key}", Input)


def choice(app: YyamaApp, key: str) -> ChoiceSelect:
    return app.screen.query_one(f"#field-{key}", ChoiceSelect)


async def open_tab(pilot: Pilot[None], app: YyamaApp) -> SettingsScreen:
    await pilot.press("6")
    screen = app.screen
    assert isinstance(screen, SettingsScreen)
    # The first read has ended when the home line is filled.
    await wait_until(pilot, lambda: text_of(app, "#install-version") != "")
    # The tab reads once at mount and once when it is shown. A change that a test makes
    # between the two reads would be put back by the second one.
    await wait_until(pilot, lambda: not screen._loading)
    await pilot.pause()
    return screen


async def type_and_save(pilot: Pilot[None], app: YyamaApp, key: str, value: str) -> None:
    box = field(app, key)
    box.focus()
    box.value = value
    # The focus and the text are applied by the app; Enter must not arrive before them.
    await pilot.pause()
    await pilot.press("enter")


def has(shown: Notices, severity: str, text: str) -> bool:
    return any(s == severity and text in message for s, message in shown)


@pytest.mark.parametrize("size", [(120, 40), (80, 24)])
async def test_the_settings_load_with_the_default_marks(
    run_tui: RunTui, fakes: FakeServices, size: tuple[int, int]
) -> None:
    fakes.settings.values = {"models_dir": "D:/models", "default_install": "b12774-cuda"}
    fakes.settings.install_ids = ["b12700-cpu", "b12774-cuda"]
    fakes.settings.profile_names = ["fast"]
    fakes.settings.home_env = "C:/data"
    async with run_tui(size=size) as (app, pilot):
        await open_tab(pilot, app)
        assert field(app, "installs_dir").value == "home/bin"
        assert text_of(app, "#status-installs_dir") == "(default)"
        assert field(app, "models_dir").value == "D:/models"
        assert text_of(app, "#status-models_dir") == ""
        assert choice(app, "theme").value == "dark"
        assert choice(app, "dashboard_layout").value == "classic"
        assert text_of(app, "#status-dashboard_layout") == "(default)"
        assert choice(app, "default_install").value == "b12774-cuda"
        assert choice(app, "default_profile").value == NOT_SET
        assert field(app, "port_range_start").value == "8080"
        assert text_of(app, "#install-data") == "home"
        assert text_of(app, "#install-env") == "C:/data"
        assert text_of(app, "#install-version") == "9.9.9"
        # The unset button of a setting at its default is disabled.
        assert app.screen.query_one("#unset-installs_dir", Button).disabled
        assert not app.screen.query_one("#unset-models_dir", Button).disabled
        for button in app.screen.query(KeyButton):
            assert button.region.right <= size[0]
        # Loading is not a change: nothing was saved by the first read.
        # (`dashboard_layout` is the read of the Dashboard, the first tab.)
        reads = ("snapshot", "dashboard_layout")
        assert [name for name, _ in fakes.settings.calls if name not in reads] == []


async def test_the_choices_list_the_existing_installs_and_profiles(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.settings.install_ids = ["b12700-cpu", "b12774-cuda"]
    fakes.settings.profile_names = ["fast", "inkling"]
    fakes.settings.values = {"default_profile": "gone"}
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        installs = [value for _, value in choice(app, "default_install")._options]  # pyright: ignore[reportPrivateUsage]
        assert installs == [NOT_SET, "b12700-cpu", "b12774-cuda"]
        profiles = [str(prompt) for prompt, _ in choice(app, "default_profile")._options]  # pyright: ignore[reportPrivateUsage]
        # A default that names a profile that is gone is shown as missing, not hidden.
        assert profiles == ["(not set)", "fast", "inkling", "gone (missing)"]
        assert choice(app, "default_profile").value == "gone"


async def test_the_light_theme_at_start_is_not_reset_by_opening_settings(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.settings.stored_theme = "light"
    fakes.settings.values = {"theme": "light"}
    async with run_tui(theme="light") as (app, pilot):
        await open_tab(pilot, app)
        await pilot.pause(0.2)
        assert choice(app, "theme").value == "light"
        assert app.theme == "textual-light"
        assert all(name not in ("set_theme", "set", "unset") for name, _ in fakes.settings.calls)


async def test_a_folder_is_saved_and_the_screen_says_that_nothing_moved(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.settings.changes = {"installs_dir": (2, 5)}
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        shown = capture_notices(app, monkeypatch)
        await type_and_save(pilot, app, "installs_dir", "D:/llama")
        await wait_until(
            pilot, lambda: ("set", ("installs_dir", "D:/llama")) in fakes.settings.calls
        )
        await wait_until(pilot, lambda: "No files were moved" in text_of(app, "#status"))
        status = text_of(app, "#status")
        assert "Saved: Installs folder: D:/llama." in status
        # The count of records that point outside the new folder.
        assert "2 of 5 install records" in status
        assert has(shown, "information", "No files were moved")
        assert has(shown, "warning", "2 of 5 install records")
        assert text_of(app, "#status-installs_dir") == ""
        assert not app.screen.query_one("#unset-installs_dir", Button).disabled


async def test_a_refused_folder_shows_the_reason_and_keeps_the_text(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.settings.refuse = {
        "models_dir": YyamaError("Refused: D:/data is the data folder.", "Use a folder of its own.")
    }
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        shown = capture_notices(app, monkeypatch)
        await type_and_save(pilot, app, "models_dir", "D:/data")
        await wait_until(pilot, lambda: has(shown, "error", "is the data folder"))
        status = text_of(app, "#status")
        assert "Error: Not saved." in status
        assert "Use a folder of its own." in status
        # The typed text stays, so a typo is not lost.
        assert field(app, "models_dir").value == "D:/data"
        assert fakes.settings.values == {}


async def test_a_folder_change_is_refused_while_a_download_runs(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.installs.release_info = make_release()
    fakes.installs.install_result = InstallResult("installed", make_install(), True)
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        shown = capture_notices(app, monkeypatch)
        # Start the install through the app's transfer manager, as the llama.cpp tab does.
        installs = fakes.installs
        app.transfers.start(
            TransferJob(
                kind="install",
                label="b1",
                title="Install of 'b1'",
                run=lambda context: installs.install(InstallRequest(tag="b1"), context),
                describe_success=lambda result: "done",
                cancel_note="",
            )
        )
        await wait_until(pilot, fakes.installs.started.is_set)
        await type_and_save(pilot, app, "installs_dir", "D:/llama")
        await wait_until(pilot, lambda: has(shown, "error", "A download runs"))
        assert all(name != "set" for name, _ in fakes.settings.calls)
        # Settings that are not folders are not blocked.
        await type_and_save(pilot, app, "port_range_start", "9000")
        await wait_until(
            pilot, lambda: ("set", ("port_range_start", "9000")) in fakes.settings.calls
        )


async def test_an_invalid_port_shows_the_message_of_the_feature(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.settings.refuse = {
        "port_range_start": YyamaError("'80x' is not a port number.", "Use a whole number.")
    }
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        shown = capture_notices(app, monkeypatch)
        await type_and_save(pilot, app, "port_range_start", "80x")
        await wait_until(pilot, lambda: has(shown, "error", "is not a port number"))
        assert "Not saved." in text_of(app, "#status")


async def test_an_empty_folder_is_not_sent(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        await type_and_save(pilot, app, "models_dir", "  ")
        await wait_until(pilot, lambda: "Not saved." in text_of(app, "#status"))
        assert all(name != "set" for name, _ in fakes.settings.calls)


async def test_the_theme_applies_at_once_and_is_stored(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        before = app.theme_variables["background"]
        choice(app, "theme").value = "light"
        await wait_until(pilot, lambda: fakes.settings.stored_theme == "light")
        # The fake stores in the worker thread; the screen shows the result a moment later.
        await wait_until(pilot, lambda: "Theme: light" in text_of(app, "#status"))
        assert app.yyama_theme == "light"
        assert app.theme == "textual-light"
        assert app.theme_variables["background"] != before
        assert "Theme: light" in text_of(app, "#status")
        assert text_of(app, "#status-theme") == ""
        choice(app, "theme").value = "dark"
        await wait_until(pilot, lambda: fakes.settings.stored_theme == "dark")
        await wait_until(pilot, lambda: app.theme == "textual-dark")


async def test_a_default_install_is_saved_when_chosen_and_unset_when_cleared(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.settings.install_ids = ["b12700-cpu", "b12774-cuda"]
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        choice(app, "default_install").value = "b12774-cuda"
        await wait_until(
            pilot, lambda: ("set", ("default_install", "b12774-cuda")) in fakes.settings.calls
        )
        await wait_until(pilot, lambda: not app.screen.query_one("#unset-default_install").disabled)
        choice(app, "default_install").value = NOT_SET
        await wait_until(pilot, lambda: ("unset", "default_install") in fakes.settings.calls)
        assert "default_install" not in fakes.settings.values


async def test_a_refused_choice_goes_back_to_the_stored_value(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.settings.install_ids = ["b12774-cuda"]
    fakes.settings.refuse = {"default_install": YyamaError("There is no install 'b12774-cuda'.")}
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        choice(app, "default_install").value = "b12774-cuda"
        await wait_until(pilot, lambda: "Not saved." in text_of(app, "#status"))
        await wait_until(pilot, lambda: choice(app, "default_install").value == NOT_SET)


async def test_unset_returns_a_setting_to_its_default_by_button_and_by_key(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    fakes.settings.values = {"models_dir": "D:/models", "port_range_start": "9000"}
    fakes.settings.changes = {"models_dir": (1, 3)}
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot, app)
        # By the button of the row.
        await pilot.click("#unset-models_dir")
        await wait_until(pilot, lambda: ("unset", "models_dir") in fakes.settings.calls)
        await wait_until(pilot, lambda: field(app, "models_dir").value == "home/models")
        await wait_until(pilot, lambda: "1 of 3 model records" in text_of(app, "#status"))
        assert text_of(app, "#status-models_dir") == "(default)"
        assert "1 of 3 model records" in text_of(app, "#status")
        assert app.screen.query_one("#unset-models_dir", Button).disabled
        # By the key, for the field that has the focus.
        field(app, "port_range_start").focus()
        await pilot.pause()
        assert screen.check_action("unset", ()) is True
        await pilot.press("ctrl+r")
        await wait_until(pilot, lambda: ("unset", "port_range_start") in fakes.settings.calls)
        await wait_until(pilot, lambda: field(app, "port_range_start").value == "8080")
        assert screen.check_action("unset", ()) is None


async def test_save_and_unset_need_a_focused_setting(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot, app)
        app.set_focus(None)
        await pilot.pause()
        assert screen.check_action("save", ()) is None
        assert screen.check_action("unset", ()) is None
        field(app, "models_dir").focus()
        await pilot.pause()
        assert screen.check_action("save", ()) is True
        # ctrl+s saves the text that is in the field.
        field(app, "models_dir").value = "D:/m"
        await pilot.press("ctrl+s")
        await wait_until(pilot, lambda: ("set", ("models_dir", "D:/m")) in fakes.settings.calls)


async def test_an_edit_that_is_not_saved_survives_a_new_read(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        screen = await open_tab(pilot, app)
        field(app, "models_dir").value = "D:/half-typed"
        await pilot.pause()
        screen.load()
        await wait_until(pilot, lambda: fakes.settings.calls.count(("snapshot", None)) >= 2)
        await pilot.pause()
        assert field(app, "models_dir").value == "D:/half-typed"


async def test_a_read_error_is_shown(
    run_tui: RunTui, fakes: FakeServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes.settings.error = YyamaError("config.toml is not valid.")
    async with run_tui() as (app, pilot):
        shown = capture_notices(app, monkeypatch)
        await pilot.press("6")
        await wait_until(pilot, lambda: has(shown, "error", "config.toml is not valid."))


async def test_the_dashboard_layout_is_stored_and_the_dashboard_uses_it(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        await open_tab(pilot, app)
        choice(app, "dashboard_layout").value = "charts"
        await wait_until(
            pilot, lambda: ("set", ("dashboard_layout", "charts")) in fakes.settings.calls
        )
        await wait_until(pilot, lambda: text_of(app, "#status-dashboard_layout") == "")
        assert not app.screen.query_one("#unset-dashboard_layout", Button).disabled
        await pilot.press("escape", "1")
        await wait_until(pilot, lambda: app.screen.has_class("-layout-charts"))
