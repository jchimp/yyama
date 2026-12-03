from collections.abc import Callable
from typing import ClassVar

import pytest
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Input, Sparkline, Static

from tests.tui.fakes import FakeServices
from yyama.core.errors import YyamaError
from yyama.tui.context import AppContext
from yyama.tui.navigation import Navigation
from yyama.tui.transfers import TransferManager
from yyama.tui.widgets.action_bar import ActionBar, KeyButton
from yyama.tui.widgets.dialogs import ConfirmDialog, TextInputDialog
from yyama.tui.widgets.glyphs import ASCII, UNICODE, box_to_ascii, sparkline_text
from yyama.tui.widgets.line_chart import ChartSeries, LineChart
from yyama.tui.widgets.notice import error_text, show_error, show_info
from yyama.tui.widgets.sparkline_panel import SparklinePanel


class WidgetApp(App[None]):
    """A plain app that shows widgets. With `ascii_mode`, it has a yyama context."""

    def __init__(self, make: Callable[[], list[Widget]], *, ascii_mode: bool = False) -> None:
        super().__init__()
        self._make = make
        if ascii_mode:
            self.context = AppContext(
                FakeServices().services(), TransferManager(self), Navigation(lambda _: None), True
            )

    def compose(self) -> ComposeResult:
        yield from self._make()


def plain(widget: Widget) -> str:
    rendered = widget.render()
    return rendered.plain if isinstance(rendered, Text) else str(rendered)


# Line chart


async def test_line_chart_legend_names_each_series_with_its_newest_value() -> None:
    chart = LineChart("Tokens per second", unit="t/s")
    async with WidgetApp(lambda: [chart]).run_test(size=(80, 20)) as pilot:
        chart.set_series(
            [ChartSeries("gen", [10.0, None, 42.06]), ChartSeries("prompt", [1.0, None])]
        )
        await pilot.pause()
        assert chart.legend_text() == "Tokens per second  ● gen 42.1 t/s  ■ prompt n/a"


async def test_line_chart_draws_axes_and_follows_the_theme() -> None:
    chart = LineChart()
    async with WidgetApp(lambda: [chart]).run_test(size=(60, 16)) as pilot:
        chart.set_series([ChartSeries("gen", [float(n) for n in range(30)])])
        await pilot.pause()
        canvas = chart.query_one(".line-chart--plot")
        drawn = plain(canvas)
        assert "seconds ago" in drawn
        assert "│" in drawn or "┤" in drawn
        dark_color = chart._series_color(0)
        pilot.app.theme = "textual-light"
        await pilot.pause()
        assert chart._series_color(0) != dark_color


async def test_line_chart_with_no_data_shows_n_a() -> None:
    chart = LineChart("Load")
    async with WidgetApp(lambda: [chart]).run_test(size=(60, 16)) as pilot:
        chart.set_series([ChartSeries("gpu", [None, None])])
        await pilot.pause()
        assert chart.legend_text() == "Load  ● gpu n/a"


async def test_line_chart_with_a_fixed_top_keeps_its_scale() -> None:
    chart = LineChart(y_max=100)
    async with WidgetApp(lambda: [chart]).run_test(size=(60, 16)) as pilot:
        # A load of 10% must stay low in the chart: the axis does not follow the values.
        chart.set_series([ChartSeries("CPU", [10.0, 10.0, 10.0])])
        await pilot.pause()
        drawn = plain(chart.query_one(".line-chart--plot"))
        for tick in ("100", "75", "50", "25"):
            assert tick in drawn


async def test_line_chart_in_ascii_mode_has_no_box_characters() -> None:
    chart = LineChart("Rate")
    async with WidgetApp(lambda: [chart], ascii_mode=True).run_test(size=(60, 16)) as pilot:
        chart.set_series([ChartSeries("gen", [1.0, 5.0, 3.0]), ChartSeries("p", [2.0, 2.0, 2.0])])
        await pilot.pause()
        drawn = plain(chart.query_one(".line-chart--plot"))
        assert not any("─" <= char <= "⣿" for char in drawn)
        assert "*" in drawn
        assert chart.legend_text() == "Rate  * gen 3.0  + p 2.0"


# Sparkline panel


async def test_sparkline_panel_shows_the_newest_value_or_n_a() -> None:
    panel = SparklinePanel("CPU")
    async with WidgetApp(lambda: [panel]).run_test(size=(40, 6)) as pilot:
        assert panel.value_text == "n/a"
        panel.update_values([10.0, None, 23.4])
        await pilot.pause()
        assert plain(panel.query_one(".sparkline-panel--head", Static)) == "CPU 23%"
        assert list(panel.query_one(Sparkline).data or []) == [10.0, 23.4]
        panel.update_values([10.0, None])
        await pilot.pause()
        assert plain(panel.query_one(".sparkline-panel--head", Static)) == "CPU n/a"


async def test_sparkline_panel_with_no_label_shows_the_value_only() -> None:
    panel = SparklinePanel("", format_value=lambda value: f"{value:.0f} W")
    async with WidgetApp(lambda: [panel]).run_test(size=(40, 6)) as pilot:
        assert plain(panel.query_one(".sparkline-panel--head", Static)) == "n/a"
        panel.update_values([350.0])
        await pilot.pause()
        assert plain(panel.query_one(".sparkline-panel--head", Static)) == "350 W"


async def test_sparkline_panel_with_a_custom_format_in_ascii_mode() -> None:
    panel = SparklinePanel("VRAM", format_value=lambda value: f"{value:.1f} GiB")
    async with WidgetApp(lambda: [panel], ascii_mode=True).run_test(size=(20, 6)) as pilot:
        panel.update_values([0.0, 12.0, 24.0])
        await pilot.pause()
        assert plain(panel.query_one(".sparkline-panel--head", Static)) == "VRAM 24.0 GiB"
        assert not panel.query(Sparkline)
        line = plain(panel.query_one(".sparkline-panel--line", Static))
        assert line == "_+@"


def test_sparkline_text() -> None:
    assert sparkline_text([0.0, 50.0, 100.0], 10, ASCII.spark) == "_+@"
    assert sparkline_text([1.0, 2.0, 3.0, 4.0], 2, UNICODE.spark) == "▆█"
    assert sparkline_text([], 5, ASCII.spark) == ""
    assert sparkline_text([0.0, 0.0], 5, ASCII.spark) == "__"


def test_box_to_ascii() -> None:
    assert box_to_ascii("┌──┐\n│ab│\n└┴─┘") == "+--+\n|ab|\n++-+"


# Action bar


class ActionScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("s", "start", "Start"),
        Binding("x", "stop", "Stop"),
        Binding("h", "hidden", "Hidden"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.ran: list[str] = []
        self.can_stop = False

    def compose(self) -> ComposeResult:
        yield ActionBar("s", "x", "h")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "stop":
            return True if self.can_stop else None
        return action != "hidden"

    def action_start(self) -> None:
        self.ran.append("start")

    def action_stop(self) -> None:
        self.ran.append("stop")


class ActionApp(App[None]):
    def on_mount(self) -> None:
        self.push_screen(ActionScreen())


async def test_action_bar_buttons_show_keys_and_run_the_action() -> None:
    async with ActionApp().run_test(size=(60, 6)) as pilot:
        screen = pilot.app.screen
        assert isinstance(screen, ActionScreen)
        buttons = {button.binding.key: button for button in screen.query(KeyButton)}
        assert str(buttons["s"].label) == "[s] Start"
        await pilot.click(buttons["s"])
        await pilot.pause()
        assert screen.ran == ["start"]
        await pilot.press("s")
        assert screen.ran == ["start", "start"]


async def test_action_bar_follows_check_action() -> None:
    async with ActionApp().run_test(size=(60, 6)) as pilot:
        screen = pilot.app.screen
        assert isinstance(screen, ActionScreen)
        buttons = {button.binding.key: button for button in screen.query(KeyButton)}
        assert buttons["x"].disabled
        assert not buttons["h"].display
        await pilot.click(buttons["x"])
        assert screen.ran == []
        screen.can_stop = True
        screen.refresh_bindings()
        await pilot.pause()
        assert not buttons["x"].disabled
        await pilot.click(buttons["x"])
        await pilot.pause()
        assert screen.ran == ["stop"]


def test_action_bar_refuses_a_key_with_no_binding() -> None:
    class Broken(Screen[None]):
        def compose(self) -> ComposeResult:
            yield ActionBar("z")

    class BrokenApp(App[None]):
        def on_mount(self) -> None:
            self.push_screen(Broken())

    async def run() -> None:
        async with BrokenApp().run_test():
            pass

    import asyncio

    with pytest.raises(ValueError, match="no binding for the key 'z'"):
        asyncio.run(run())


# Dialogs


async def open_dialog(dialog: ConfirmDialog | TextInputDialog, keys: list[str]) -> list[object]:
    results: list[object] = []
    app = WidgetApp(list)
    async with app.run_test(size=(80, 20)) as pilot:
        app.push_screen(dialog, results.append)
        await pilot.pause()
        await pilot.press(*keys)
        await pilot.pause()
    return results


@pytest.mark.parametrize(
    ("keys", "answer"), [(["y"], True), (["n"], False), (["escape"], False), (["enter"], False)]
)
async def test_confirm_dialog_answers(keys: list[str], answer: bool) -> None:
    # Enter presses the focused button, which is No: Enter must not delete by accident.
    assert await open_dialog(ConfirmDialog("Remove 'smol'?", detail="4.2 GiB"), keys) == [answer]


async def test_confirm_dialog_yes_by_click() -> None:
    results: list[object] = []
    app = WidgetApp(list)
    async with app.run_test(size=(80, 20)) as pilot:
        app.push_screen(ConfirmDialog("Remove?", yes_label="Remove"), results.append)
        await pilot.pause()
        assert "[y] Remove" in str(app.screen.query_one("#yes").render())
        await pilot.click("#yes")
        await pilot.pause()
    assert results == [True]


async def test_text_input_dialog_returns_the_text() -> None:
    dialog = TextInputDialog("New alias", value="sm")
    assert await open_dialog(dialog, ["end", "o", "l", "enter"]) == ["smol"]


async def test_text_input_dialog_selects_the_old_text_so_typing_replaces_it() -> None:
    dialog = TextInputDialog("New alias", value="old")
    assert await open_dialog(dialog, ["n", "e", "w", "enter"]) == ["new"]


async def test_text_input_dialog_escape_returns_none() -> None:
    assert await open_dialog(TextInputDialog("New alias"), ["a", "escape"]) == [None]


async def test_text_input_dialog_keeps_an_invalid_text_open() -> None:
    def no_spaces(text: str) -> str | None:
        return "An alias has no spaces." if " " in text else None

    results: list[object] = []
    app = WidgetApp(list)
    async with app.run_test(size=(80, 20)) as pilot:
        app.push_screen(TextInputDialog("New alias", validate=no_spaces), results.append)
        await pilot.pause()
        await pilot.press("a", "space", "b", "enter")
        await pilot.pause()
        assert results == []
        error = app.screen.query_one(".dialog--error", Static)
        assert plain(error) == "Error: An alias has no spaces."
        app.screen.query_one(Input).value = "ab"
        await pilot.press("enter")
        await pilot.pause()
    assert results == ["ab"]


# Notices


def test_error_text_puts_the_hint_on_its_own_line() -> None:
    assert error_text(YyamaError("No model 'x'.", "Use `yyama pull` first.")) == (
        "No model 'x'.\nUse `yyama pull` first."
    )
    assert error_text(YyamaError("Failed.")) == "Failed."


async def test_show_error_and_show_info_notify(monkeypatch: pytest.MonkeyPatch) -> None:
    app = WidgetApp(list)
    sent: list[tuple[str, str, str]] = []

    def notify(
        message: str, *, title: str = "", severity: str = "information", **_: object
    ) -> None:
        sent.append((message, title, severity))

    async with app.run_test() as pilot:
        monkeypatch.setattr(app, "notify", notify)
        show_error(app, YyamaError("Bad [b]value[/b].", "Fix it."))
        show_info(app, "Done.")
        await pilot.pause()
    assert sent == [
        ("Bad [b]value[/b].\nFix it.", "Error", "error"),
        ("Done.", "", "information"),
    ]
