import re
from pathlib import Path

import pytest
from textual.widgets import Footer, Static
from textual.widgets._footer import FooterKey

from tests.support import loaded_after
from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.tui.app import YyamaApp, read_start_theme, screen_class
from yyama.tui.screens.base import NARROW, WIDE, YyamaScreen
from yyama.tui.screens.dashboard import DashboardScreen, StartProfileTask
from yyama.tui.screens.help import HelpScreen
from yyama.tui.tabs import TAB_IDS, TABS, TabId, TabSpec
from yyama.tui.transfers import TransferContext, TransferJob
from yyama.tui.widgets.action_bar import KeyButton
from yyama.tui.widgets.dialogs import ConfirmDialog
from yyama.tui.widgets.tab_bar import TabLabel

SCREENS_DIR = Path(__file__).parents[2] / "src" / "yyama" / "tui" / "screens"


def body_text(app: YyamaApp) -> str:
    return "\n".join(str(widget.render()) for widget in app.screen.query(".screen-body Static"))


async def test_the_app_starts_on_the_dashboard_with_six_tabs(run_tui: RunTui) -> None:
    async with run_tui() as (app, _):
        assert isinstance(app.screen, DashboardScreen)
        labels = [label.tab_id for label in app.screen.query(TabLabel)]
        assert labels == [tab.id for tab in TABS]
        assert app.screen.query_one("#servers-panel").border_title == "Servers"


@pytest.mark.parametrize("spec", TABS, ids=lambda spec: spec.id)
async def test_every_tab_opens_by_its_number_key(run_tui: RunTui, spec: TabSpec) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press(spec.key)
        await pilot.pause()
        assert app.current_mode == spec.id
        assert type(app.screen) is screen_class(spec.id)
        active = app.screen.query_one("TabLabel.-active", TabLabel)
        assert active.tab_id == spec.id
        assert str(active.render()) == f"[{spec.key} {spec.title}]"


@pytest.mark.parametrize("tab_id", [tab.id for tab in TABS])
async def test_every_tab_opens_by_a_click(run_tui: RunTui, tab_id: TabId) -> None:
    async with run_tui() as (app, pilot):
        if tab_id == "dashboard":
            await pilot.press("2")
        await pilot.click(f"#tab-{tab_id}")
        await pilot.pause()
        assert app.current_mode == tab_id
        assert type(app.screen) is screen_class(tab_id)


async def test_brackets_step_through_the_tabs_and_around(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press("right_square_bracket")
        assert app.current_mode == "hugging-face"
        # The search field has the focus there and would take the bracket: leave it first.
        await pilot.press("escape", "left_square_bracket", "left_square_bracket")
        assert app.current_mode == "settings"


async def test_a_screen_keeps_its_state_across_tab_changes(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        first = app.screen
        await pilot.press("3", "1")
        assert app.screen is first


async def test_the_theme_switch_applies_at_once_and_is_stored(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    async with run_tui() as (app, pilot):
        dark_background = app.theme_variables["background"]
        await pilot.press("6")
        await app.run_action("set_theme('light')")
        await pilot.pause()
        assert app.yyama_theme == "light"
        assert app.theme == "textual-light"
        assert app.theme_variables["background"] != dark_background
        await wait_until(pilot, lambda: fakes.settings.stored_theme == "light")


async def test_an_unknown_theme_is_refused(run_tui: RunTui, fakes: FakeServices) -> None:
    async with run_tui() as (app, pilot):
        await app.run_action("set_theme('blue')")
        await pilot.pause()
        assert app.yyama_theme == "dark"
        assert ("set_theme", "blue") not in fakes.settings.calls


async def test_the_app_starts_with_the_light_theme(run_tui: RunTui) -> None:
    async with run_tui(theme="light") as (app, _):
        assert app.theme == "textual-light"


def test_a_broken_config_starts_dark_and_keeps_the_error(fakes: FakeServices) -> None:
    fakes.settings.error = YyamaError("config.toml is not valid.")
    theme, error = read_start_theme(fakes.services())
    assert theme == "dark"
    assert error is fakes.settings.error


async def test_help_opens_with_the_question_mark_and_closes_with_escape(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press("4", "question_mark")
        assert isinstance(app.screen, HelpScreen)
        text = "\n".join(str(widget.render()) for widget in app.screen.query(Static))
        assert "Help: Profiles" in text
        assert "Quit does not stop the servers" in text
        await pilot.press("escape")
        assert type(app.screen).__name__ == "ProfilesScreen"


async def test_tab_keys_and_quit_do_nothing_while_a_dialog_is_open(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        app.push_screen(ConfirmDialog("Remove?"))
        await pilot.pause()
        await pilot.press("3", "q", "question_mark")
        assert isinstance(app.screen, ConfirmDialog)
        assert app.current_mode == "dashboard"
        assert app.is_running


async def test_q_quits(run_tui: RunTui) -> None:
    async with run_tui() as (app, pilot):
        await pilot.press("q")
        await pilot.pause()
        assert app.return_code == 0


async def test_the_layout_class_follows_the_width(run_tui: RunTui) -> None:
    async with run_tui(size=(80, 24)) as (app, _):
        assert app.screen.has_class(NARROW)
        assert not app.screen.has_class(WIDE)
    async with run_tui(size=(120, 40)) as (app, _):
        assert app.screen.has_class(WIDE)


async def test_ascii_mode_marks_the_app(run_tui: RunTui) -> None:
    async with run_tui(ascii_mode=True) as (app, _):
        assert app.has_class("-ascii")
        assert app.context.ascii


async def test_the_palette_lists_tabs_themes_and_screen_actions(run_tui: RunTui) -> None:
    async with run_tui() as (app, _):
        titles = [command.title for command in app.get_system_commands(app.screen)]
        assert "Open Hugging Face" in titles
        assert "Theme light" in titles
        # Textual's picker lists themes that yyama does not store.
        assert "Theme" not in titles
        assert "Quit" in titles


async def test_navigation_hands_a_task_to_the_target_screen(
    run_tui: RunTui, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[object] = []
    monkeypatch.setattr(DashboardScreen, "on_task", lambda self, task: received.append(task))
    async with run_tui() as (app, pilot):
        await pilot.press("4")
        screen = app.screen
        assert isinstance(screen, YyamaScreen)
        screen.go_to("dashboard", StartProfileTask("fast"))
        await pilot.pause()
        assert app.current_mode == "dashboard"
        assert received == [StartProfileTask("fast")]
        # Asked again while the tab is open: the screen gets it at once.
        app.navigation.go("dashboard", StartProfileTask("slow"))
        await pilot.pause()
        assert received == [StartProfileTask("fast"), StartProfileTask("slow")]


@pytest.mark.parametrize("tcss", sorted(SCREENS_DIR.glob("*.tcss")), ids=lambda path: path.name)
def test_every_rule_of_a_screen_css_file_starts_with_its_screen(tcss: Path) -> None:
    # Textual applies screen CSS to the whole app; a rule without the screen name would
    # change the other tabs too.
    screen = next(cls for cls in map(screen_class, TAB_IDS) if tcss.name == cls.CSS_PATH)
    text = re.sub(r"/\*.*?\*/", "", tcss.read_text(encoding="utf-8"), flags=re.DOTALL)
    depth = 0
    selector = ""
    for char in text:
        if char == "{":
            if depth == 0:
                for part in selector.split(","):
                    assert part.strip().startswith(screen.__name__), part.strip()
                selector = ""
            depth += 1
        elif char == "}":
            depth -= 1
        elif depth == 0:
            selector += char


@pytest.mark.parametrize("ascii_mode", [True, False])
@pytest.mark.parametrize("spec", TABS, ids=lambda spec: spec.id)
async def test_every_tab_screen_carries_the_ascii_class_of_the_app(
    run_tui: RunTui, spec: TabSpec, ascii_mode: bool
) -> None:
    # A screen .tcss rule must start with the screen class, so ASCII borders are written as
    # `FilesScreen.-ascii ...`. The base class sets the class; a screen does not.
    async with run_tui(ascii_mode=ascii_mode) as (app, pilot):
        await pilot.press(spec.key)
        await wait_until(pilot, lambda: type(app.screen) is screen_class(spec.id))
        assert app.screen.has_class("-ascii") is ascii_mode


def footer_line(footer: Footer) -> str:
    """Draw the keys of the footer at their places, as the terminal shows them."""
    line = [" "] * footer.region.width
    for key in footer.query(FooterKey):
        text = key.render().plain
        for index, char in enumerate(text[: key.region.width]):
            column = key.region.x - footer.region.x + index
            if 0 <= column < len(line):
                line[column] = char
    return "".join(line)


def footer_keys(app: YyamaApp) -> list[FooterKey]:
    return list(app.screen.query_one(Footer).query(FooterKey))


def footer_ready(app: YyamaApp, descriptions: set[str]) -> bool:
    keys = footer_keys(app)
    shown = {key.description for key in keys}
    return descriptions <= shown and all(key.region.width > 0 for key in keys)


@pytest.mark.parametrize("transfer", [False, True], ids=["idle", "transfer"])
@pytest.mark.parametrize("spec", TABS, ids=lambda spec: spec.id)
async def test_the_footer_fits_in_80_columns_on_every_tab(
    run_tui: RunTui, spec: TabSpec, transfer: bool
) -> None:
    # Fits means: the footer has nothing to scroll, each key lies inside the footer, and no two
    # keys overlap. The palette key is docked right: it overlaps the last key when the keys
    # are too wide, and that is how "? Help" was cut on the Profiles tab.
    def job(context: TransferContext) -> str:
        # The app cancels it when it quits at the end of the test.
        context.cancel.wait(5)
        return "done"

    expected = {"Quit", "Help", "palette"} | ({"Cancel transfer"} if transfer else set())
    async with run_tui(size=(80, 24)) as (app, pilot):
        await pilot.press(spec.key)
        await wait_until(pilot, lambda: type(app.screen) is screen_class(spec.id))
        if spec.id == "hugging-face":
            # The search field has the focus, and the app keys are not active while it has.
            await pilot.press("escape")
        if transfer:
            app.transfers.start(TransferJob("pull", "x", "Pull of 'x'", job, str, ""))
        await wait_until(pilot, lambda: footer_ready(app, expected))
        # No await from here: a bindings refresh recomposes the footer, and its new keys have
        # no place until the next layout.
        footer = app.screen.query_one(Footer)
        keys = footer_keys(app)
        line = footer_line(footer)
        assert footer.virtual_size.width <= footer.size.width, line
        for key in keys:
            assert footer.region.contains_region(key.region), line
        for index, key in enumerate(keys):
            for other in keys[index + 1 :]:
                assert not key.region.overlaps(other.region), line


async def test_the_footer_leaves_out_screen_keys_that_have_a_button(run_tui: RunTui) -> None:
    async with run_tui(size=(80, 24)) as (app, pilot):
        await pilot.press("4")
        await wait_until(pilot, lambda: footer_ready(app, {"Quit", "Help"}))
        shown = {key.description for key in footer_keys(app)}
        assert "New" not in shown
        buttons = [str(button.label) for button in app.screen.query(KeyButton)]
        assert "[n] New" in buttons
        # The help still lists every key of the tab.
        await pilot.press("question_mark")
        await wait_until(pilot, lambda: isinstance(app.screen, HelpScreen))
        keys = str(app.screen.query_one("#help-screen-keys", Static).render())
        assert "New" in keys


def test_the_import_of_the_app_loads_only_what_the_first_frame_needs() -> None:
    # Each of these makes `yyama tui` slower to draw its first frame. The HTTP client and
    # NVML load in the worker of the first sample; the other tabs load when they open.
    unwanted = (
        "typer",
        "httpx",
        "numpy",
        "gguf",
        "huggingface_hub",
        "pynvml",
        "yyama.tui.screens.hugging_face",
        "yyama.tui.screens.files",
        "yyama.tui.screens.profiles",
        "yyama.tui.screens.llama_cpp",
        "yyama.tui.screens.settings",
    )
    assert loaded_after("import yyama.tui.app", unwanted) == []
