"""A line chart with axes for one or more named series (PRD 5.2, token chart).

Built on `textual-plotext`. The colors of the series come from theme variables, so the chart
follows a theme change. The legend line names each series with its marker and its newest
value, so a series is never told apart by color only.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult, RenderResult
from textual.color import Color
from textual.content import Content
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Static
from textual_plotext import PlotextPlot

from yyama.tui.app_access import app_of
from yyama.tui.context import is_ascii
from yyama.tui.widgets.glyphs import box_to_ascii, glyphs_for

SERIES_COLOR_VARIABLES: tuple[str, ...] = ("primary", "accent", "success", "warning")
"""Theme variables that give the colors of the series, in order."""

NOT_AVAILABLE = "n/a"


@dataclass(frozen=True)
class ChartSeries:
    """One line of a chart.

    Attributes:
        name: The name in the legend, for example `gen`.
        values: One value per sample, oldest first, for example `RingBuffer.to_list()`. None
            is a sample with no reading; the line skips it.
    """

    name: str
    values: Sequence[float | None]


def _format_number(value: float) -> str:
    return f"{value:.1f}"


class _PlotCanvas(PlotextPlot):
    """The plot area. In ASCII mode its frame is drawn with `-`, `|` and `+`."""

    def __init__(self, ascii_mode: bool) -> None:
        super().__init__(classes="line-chart--plot")
        self._ascii_mode = ascii_mode

    def render(self) -> RenderResult:
        rendered = super().render()
        if self._ascii_mode and isinstance(rendered, Text):
            # Text.from_ansi keeps the styles in spans; plain characters can be replaced in
            # place because the replacement has the same length.
            rendered.plain = box_to_ascii(rendered.plain)
        return rendered


class LineChart(Widget):
    """A line chart with x and y axes. The x axis is seconds before now.

    Feed it with `set_series()` once per sample. The newest sample is at x = 0.
    """

    DEFAULT_CSS = """
    LineChart {
        height: 1fr;
        min-height: 6;
    }
    LineChart > .line-chart--legend {
        height: 1;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    LineChart > .line-chart--plot {
        height: 1fr;
    }
    """

    def __init__(
        self,
        title: str = "",
        *,
        unit: str = "",
        sample_seconds: float = 1.0,
        format_value: Callable[[float], str] = _format_number,
        y_max: float | None = None,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        """Make the chart.

        Args:
            title: The text at the left of the legend line, for example `Tokens per second`.
            unit: The unit after each value in the legend, for example `t/s`.
            sample_seconds: Seconds between two samples, for the x axis.
            format_value: Makes the text of a value in the legend.
            y_max: The top of the y axis, for example 100 for a percentage. None: the axis
                follows the highest value.
            id: The widget id.
            classes: CSS classes.
        """
        super().__init__(id=id, classes=classes)
        self._y_max = y_max
        self._title = title
        self._unit = unit
        self._sample_seconds = sample_seconds
        self._format_value = format_value
        self._series: list[ChartSeries] = []

    def compose(self) -> ComposeResult:
        """Make the legend line and the plot."""
        yield Static(classes="line-chart--legend")
        yield _PlotCanvas(is_ascii(self))

    def on_mount(self) -> None:
        """Draw, and draw again on each theme change: the line colors come from the theme."""
        app_of(self).theme_changed_signal.subscribe(self, self._on_theme_changed)
        self._draw()

    def _on_theme_changed(self, theme: Theme) -> None:
        del theme
        self._draw()

    @property
    def series(self) -> list[ChartSeries]:
        """The series that are shown."""
        return list(self._series)

    def set_series(self, series: Sequence[ChartSeries]) -> None:
        """Show new data.

        Args:
            series: The lines, in legend order. The first gets the first color and marker.
        """
        self._series = list(series)
        if self.is_mounted:
            self._draw()

    def legend_text(self) -> str:
        """The legend as plain text, for example `Tokens per second  * gen 42.1 t/s`."""
        return self._legend().plain

    def _value_text(self, values: Sequence[float | None]) -> str:
        newest = values[-1] if values else None
        if newest is None:
            return NOT_AVAILABLE
        text = self._format_value(newest)
        return f"{text} {self._unit}" if self._unit else text

    def _legend(self) -> Content:
        markers = glyphs_for(self).series
        parts: list[str | tuple[str, str]] = []
        if self._title:
            parts.append((self._title, "bold"))
        for index, item in enumerate(self._series):
            variable = SERIES_COLOR_VARIABLES[index % len(SERIES_COLOR_VARIABLES)]
            parts.append("  ")
            parts.append((markers[index % len(markers)], f"${variable}"))
            parts.append(f" {item.name} {self._value_text(item.values)}")
        return Content.assemble(*parts)

    def _series_color(self, index: int) -> tuple[int, int, int]:
        variable = SERIES_COLOR_VARIABLES[index % len(SERIES_COLOR_VARIABLES)]
        return Color.parse(app_of(self).theme_variables[variable]).rgb

    def _draw(self) -> None:
        self.query_one(".line-chart--legend", Static).update(self._legend())
        canvas = self.query_one(_PlotCanvas)
        plt = canvas.plt
        plt.clear_data()
        ascii_mode = is_ascii(self)
        markers = glyphs_for(self).series
        highest = 0.0
        for index, item in enumerate(self._series):
            count = len(item.values)
            points = [
                (-(count - 1 - position) * self._sample_seconds, value)
                for position, value in enumerate(item.values)
                if value is not None
            ]
            if not points:
                continue
            highest = max(highest, *(value for _, value in points))
            plt.plot(
                [x for x, _ in points],
                [y for _, y in points],
                marker=markers[index % len(markers)] if ascii_mode else "braille",
                color=self._series_color(index),
            )
        # The y axis starts at 0: a rate that falls to half must look like half.
        if self._y_max is not None:
            plt.ylim(0, self._y_max)
            # Quarters of the scale: plotext would write `83.3` and `16.7`.
            ticks = [self._y_max * step / 4 for step in range(5)]
            plt.yticks(ticks, [f"{tick:.0f}" for tick in ticks])
        else:
            plt.ylim(0, highest * 1.1 if highest > 0 else 1)
        plt.xlabel("seconds ago")
        canvas.refresh()
