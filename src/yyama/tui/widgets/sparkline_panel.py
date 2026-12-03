"""A small chart with a label and the current value as text (PRD 5.2, hardware charts)."""

from collections.abc import Callable, Sequence

from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Sparkline, Static

from yyama.tui.context import is_ascii
from yyama.tui.widgets.glyphs import ASCII, sparkline_text

NOT_AVAILABLE = "n/a"


def format_percent(value: float) -> str:
    """Format a percentage with no decimals: `23%`.

    Args:
        value: The value, 0 to 100.
    """
    return f"{value:.0f}%"


class SparklinePanel(Widget):
    """A label with the newest value as text, over a one-line sparkline.

    Feed it with `update_values()`, for example from a `RingBuffer.to_list()`. A None value is
    a sample with no reading: it is left out of the line, and when it is the newest value the
    text says `n/a`.
    """

    DEFAULT_CSS = """
    SparklinePanel {
        height: auto;
        min-width: 10;
    }
    SparklinePanel > .sparkline-panel--head {
        height: 1;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    SparklinePanel > .sparkline-panel--line {
        height: 1;
        color: $accent;
    }
    SparklinePanel > Sparkline > .sparkline--max-color {
        color: $accent;
    }
    SparklinePanel > Sparkline > .sparkline--min-color {
        color: $accent 40%;
    }
    """

    def __init__(
        self,
        label: str,
        *,
        format_value: Callable[[float], str] = format_percent,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        """Make the panel.

        Args:
            label: The name, for example `CPU`. Empty: the head line is the value only.
            format_value: Makes the text of a value, for example `23%`.
            id: The widget id.
            classes: CSS classes.
        """
        super().__init__(id=id, classes=classes)
        self._label = label
        self._format_value = format_value
        self._values: list[float | None] = []

    def compose(self) -> ComposeResult:
        """Make the label line and the chart line."""
        yield Static(self._head_text(), classes="sparkline-panel--head", markup=False)
        if is_ascii(self):
            yield Static("", classes="sparkline-panel--line", markup=False)
        else:
            yield Sparkline([], classes="sparkline-panel--line")

    @property
    def value_text(self) -> str:
        """The text of the newest value, or `n/a`."""
        newest = self._values[-1] if self._values else None
        return NOT_AVAILABLE if newest is None else self._format_value(newest)

    def _head_text(self) -> str:
        return f"{self._label} {self.value_text}".lstrip()

    def update_values(self, values: Sequence[float | None]) -> None:
        """Show new values.

        Args:
            values: The values, oldest first. None is a sample with no reading.
        """
        self._values = list(values)
        numbers = [value for value in self._values if value is not None]
        self.query_one(".sparkline-panel--head", Static).update(self._head_text())
        line = self.query_one(".sparkline-panel--line")
        if isinstance(line, Sparkline):
            line.data = numbers
        elif isinstance(line, Static):
            line.update(sparkline_text(numbers, line.size.width or len(numbers), ASCII.spark))

    def on_resize(self) -> None:
        """Draw the ASCII line again for the new width."""
        if is_ascii(self) and self.is_mounted:
            self.update_values(self._values)
