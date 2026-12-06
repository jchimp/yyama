"""The ASCII mode (`yyama tui --ascii`) draws ASCII only, also in the parts that Textual draws."""

import pytest
from textual.pilot import Pilot
from textual.scrollbar import ScrollBar, ScrollBarRender
from textual.widgets import Select

from tests.tui.conftest import RunTui, wait_until
from tests.tui.fakes import FakeServices
from tests.tui.test_dashboard import ready_machine
from tests.tui.test_llama_cpp import make_release, open_dialog, two_installs
from tests.tui.test_profiles import open_form, seed
from yyama.tui.app import YyamaApp
from yyama.tui.tabs import TABS, TabSpec
from yyama.tui.widgets.controls import GlyphCheckbox
from yyama.tui.widgets.glyphs import AsciiScrollBarRender, use_ascii_scrollbars


@pytest.fixture
def ascii_scrollbars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the ASCII scroll bars, as `run_app` does, and restore the Textual ones after."""
    monkeypatch.setattr(ScrollBar, "renderer", ScrollBar.renderer)
    use_ascii_scrollbars()


def full_machine(fakes: FakeServices) -> None:
    """Data on every tab, so that tables, choices and scroll bars are drawn."""
    ready_machine(fakes)
    seed(fakes)
    two_installs(fakes)
    fakes.installs.release_info = make_release()


def screen_text(app: YyamaApp) -> str:
    """Return the characters of the terminal, as the app draws them."""
    strips = app.screen._compositor.render_strips()  # pyright: ignore[reportPrivateUsage]
    return "\n".join(strip.text for strip in strips)


def not_ascii(text: str) -> list[str]:
    """Return the lines of the text that have a character outside printable ASCII."""
    return [line for line in text.splitlines() if any(ord(char) > 126 for char in line)]


async def settle(pilot: Pilot[None]) -> None:
    await pilot.pause(0.1)


@pytest.mark.usefixtures("ascii_scrollbars")
@pytest.mark.parametrize("spec", TABS, ids=lambda spec: spec.id)
async def test_every_tab_draws_ascii_only(
    run_tui: RunTui, fakes: FakeServices, spec: TabSpec
) -> None:
    full_machine(fakes)
    # A small terminal, so that the lists and panels need scroll bars.
    async with run_tui(ascii_mode=True, size=(80, 20)) as (app, pilot):
        await pilot.press(spec.key)
        await settle(pilot)
        assert not_ascii(screen_text(app)) == []


@pytest.mark.usefixtures("ascii_scrollbars")
async def test_the_profile_form_draws_ascii_only(run_tui: RunTui, fakes: FakeServices) -> None:
    full_machine(fakes)
    async with run_tui(ascii_mode=True, size=(80, 20)) as (app, pilot):
        await pilot.press("4")
        await open_form(pilot, "n")
        await settle(pilot)
        text = screen_text(app)
        assert not_ascii(text) == []
        assert app.screen.query(Select)


@pytest.mark.usefixtures("ascii_scrollbars")
async def test_the_install_dialog_draws_ascii_only(run_tui: RunTui, fakes: FakeServices) -> None:
    full_machine(fakes)
    async with run_tui(ascii_mode=True) as (app, pilot):
        await pilot.press("5")
        dialog = await open_dialog(pilot, app)
        await settle(pilot)
        assert not_ascii(screen_text(app)) == []
        force = dialog.query_one("#force", GlyphCheckbox)
        assert force.render().plain.startswith("[ ]")
        force.value = True
        await wait_until(pilot, lambda: force.render().plain.startswith("[X]"))


async def test_the_select_arrows_are_ascii_in_the_ascii_mode_only(
    run_tui: RunTui, fakes: FakeServices
) -> None:
    full_machine(fakes)
    for ascii_mode, arrow in ((True, "v"), (False, "▼")):
        async with run_tui(ascii_mode=ascii_mode) as (app, pilot):
            await pilot.press("6")
            await settle(pilot)
            assert f" {arrow}" in screen_text(app)


def _bar_text(renderer: type[ScrollBarRender]) -> str:
    # A thumb whose ends fall inside a cell: Textual draws those ends with eighth blocks.
    bar = renderer.render_bar(size=10, virtual_size=37, window_size=10, position=3)
    return "".join(segment.text for segment in bar.segments)


def test_the_ascii_scroll_bar_has_no_block_characters() -> None:
    assert not_ascii(_bar_text(ScrollBarRender)) != []
    assert not_ascii(_bar_text(AsciiScrollBarRender)) == []
