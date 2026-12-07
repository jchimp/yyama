"""Widgets of the Dashboard: the hardware panel, the start failure and URL dialogs, the picker.

Their layout and colors are in `dashboard.tcss` (the panels) or in `DEFAULT_CSS` (the dialogs,
which are screens of their own).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, HorizontalGroup, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, OptionList, Static
from textual.widgets.option_list import Option

from yyama.tui.app_access import app_of
from yyama.tui.context import is_ascii
from yyama.tui.screens.dashboard_model import NOT_AVAILABLE, format_used_of_total
from yyama.tui.services.servers import GpuHistory, GpuSample, HardwareSample, History
from yyama.tui.widgets.line_chart import ChartSeries, LineChart
from yyama.tui.widgets.sparkline_panel import SparklinePanel, format_percent

_GIB = 1024**3


def short_gpu_name(name: str | None) -> str:
    """Remove the brand words that every NVIDIA card has: `RTX 3090`.

    Args:
        name: The product name, or None.
    """
    if name is None:
        return NOT_AVAILABLE
    for prefix in ("NVIDIA ", "GeForce "):
        if name.upper().startswith(prefix.upper()):
            name = name[len(prefix) :]
    return name


def format_temperature(value: float, ascii_mode: bool) -> str:
    """Write a temperature with no decimals: `71°C`, or `71 C` in ASCII mode.

    Args:
        value: Degrees Celsius.
        ascii_mode: True when the degree sign must not be used.
    """
    return f"{value:.0f}{' C' if ascii_mode else '°C'}"


def format_watts(value: float) -> str:
    """Write a power with no decimals: `287 W`.

    Args:
        value: Watts.
    """
    return f"{value:.0f} W"


def ram_text(hardware: HardwareSample | None, percent: float) -> str:
    """Write the RAM in use: `41% 26.1/64.0 GiB`, or the percentage only with no byte count.

    Args:
        hardware: The newest sample, or None before the first one.
        percent: RAM in use, 0 to 100.
    """
    if hardware is None or hardware.ram_used_bytes is None:
        return format_percent(percent)
    total = hardware.ram_total_bytes
    size = NOT_AVAILABLE if total is None else f"{total / _GIB:.1f}"
    return f"{format_percent(percent)} {hardware.ram_used_bytes / _GIB:.1f}/{size} GiB"


def vram_total_bytes(hardware: HardwareSample | None) -> int | None:
    """Return the video memory of all GPUs together, or None when no GPU gives its size.

    Args:
        hardware: The newest sample, or None before the first one.
    """
    if hardware is None:
        return None
    sizes = [gpu.vram_total_bytes for gpu in hardware.gpus if gpu.vram_total_bytes is not None]
    return sum(sizes) if sizes else None


def _empty_gpu_history() -> GpuHistory:
    return GpuHistory([], [], [], [])


class GpuGroup(Horizontal):
    """One GPU: its load and its VRAM, each with a small chart.

    The wide screen hides the load here, because the load chart of the panel has it as a
    line. Power and temperature are on the cards of the screen.
    """

    def __init__(self, index: int) -> None:
        """Make the group of one GPU.

        Args:
            index: The NVML index of the GPU.
        """
        super().__init__(classes="gpu-group hw-row", id=f"gpu-{index}")
        self.index = index
        self._gpu: GpuSample = GpuSample(index)
        self._history: GpuHistory = _empty_gpu_history()

    def compose(self) -> ComposeResult:
        """Make the two charts."""
        yield SparklinePanel(f"GPU {self.index} load", classes="gpu-load hw-compact")
        yield SparklinePanel(
            f"GPU {self.index} VRAM", format_value=self._vram_text, classes="gpu-vram"
        )

    def on_mount(self) -> None:
        """Show the data that came before the mount."""
        # Textual can mount the charts after this event.
        self.call_after_refresh(self._apply)

    def _vram_text(self, value: float) -> str:
        return format_used_of_total(value, self._gpu.vram_total_bytes)

    def show(self, gpu: GpuSample, history: GpuHistory) -> None:
        """Show a new sample and the series.

        Args:
            gpu: The newest sample of this GPU.
            history: Its series.
        """
        self._gpu = gpu
        self._history = history
        if self.is_mounted:
            self._apply()

    def _apply(self) -> None:
        # A sample can come between the mount of this group and the mount of its charts. It
        # is kept in `_gpu` and `_history`, and the call after the refresh shows it.
        if not self.query(".gpu-vram"):
            return
        self.query_one(".gpu-load", SparklinePanel).update_values(self._history.load_percent)
        self.query_one(".gpu-vram", SparklinePanel).update_values(self._history.vram_used_bytes)


class HardwarePanel(Vertical):
    """The load of the CPU and of each NVIDIA GPU as one line chart; RAM and VRAM as text.

    On a narrow screen the line chart has no room: `dashboard.tcss` hides it and shows the
    small charts with the class `hw-compact` (CPU, GPU load) in its place.
    """

    TITLE = "Hardware"

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        """Make the panel.

        Args:
            id: The widget id.
            classes: CSS classes.
        """
        super().__init__(id=id, classes=classes)
        self._hardware: HardwareSample | None = None
        self.border_title = self.TITLE

    def compose(self) -> ComposeResult:
        """Make the load chart, the CPU and RAM line, the GPU note and the GPU groups."""
        # 0 to 100 always: a load of 10% must not look like a full machine.
        yield LineChart(format_value=format_percent, y_max=100, id="load")
        with Horizontal(classes="hw-row"):
            yield SparklinePanel("CPU", id="cpu", classes="hw-compact")
            yield SparklinePanel("RAM", format_value=self._ram_text, id="ram")
        yield Static("Waiting for the first sample.", id="gpu-note", markup=False)
        yield Vertical(id="gpus")

    def _ram_text(self, value: float) -> str:
        return ram_text(self._hardware, value)

    @property
    def gpu_groups(self) -> list[GpuGroup]:
        """The groups that are shown, in index order."""
        return list(self.query(GpuGroup))

    @staticmethod
    def title_text(hardware: HardwareSample) -> str:
        """The title of the panel, with the GPU names: `Hardware: RTX 3090`.

        Args:
            hardware: The newest sample.
        """
        names = ", ".join(short_gpu_name(gpu.name) for gpu in hardware.gpus)
        return f"{HardwarePanel.TITLE}: {names}" if names else HardwarePanel.TITLE

    def show(self, hardware: HardwareSample, history: History) -> None:
        """Show a new sample and the series.

        Args:
            hardware: The newest sample.
            history: All series.
        """
        self._hardware = hardware
        self.border_title = self.title_text(hardware)
        gpu_series = {
            gpu.index: history.gpus.get(gpu.index, _empty_gpu_history()) for gpu in hardware.gpus
        }
        self.query_one("#load", LineChart).set_series(
            [
                ChartSeries("CPU", history.cpu_percent),
                *(
                    ChartSeries(f"GPU {index}", series.load_percent)
                    for index, series in gpu_series.items()
                ),
            ]
        )
        self.query_one("#cpu", SparklinePanel).update_values(history.cpu_percent)
        self.query_one("#ram", SparklinePanel).update_values(history.ram_percent)
        note = self.query_one("#gpu-note", Static)
        if not hardware.gpus:
            note.update("GPU: no NVIDIA GPU found.")
            note.display = True
        else:
            note.display = False
        groups = {group.index: group for group in self.gpu_groups}
        wanted = [gpu.index for gpu in hardware.gpus]
        if sorted(groups) != sorted(wanted):
            # Rare: a GPU appeared or went (a driver restart). Only then are widgets made.
            for index, group in groups.items():
                if index not in wanted:
                    group.remove()
            container = self.query_one("#gpus", Vertical)
            for index in wanted:
                if index not in groups:
                    groups[index] = GpuGroup(index)
                    container.mount(groups[index])
        for gpu in hardware.gpus:
            groups[gpu.index].show(gpu, gpu_series[gpu.index])


# --- Server table ----------------------------------------------------------------------------

type TableRow = tuple[str, tuple[Text, ...]]
"""The key of a row and its cells, in the order of `ServerTable.COLUMNS`."""


class ServerTable(DataTable[Text]):
    """The server list: one row per profile and per external server, selected by key.

    `set_rows()` changes only the cells that changed, so a redraw each second is cheap. The
    rows are made again only when the set of rows or the width changes; the cursor then stays
    on the same key.
    """

    COLUMNS: ClassVar[tuple[tuple[str, str, int | None], ...]] = (
        ("state", "State", 12),
        ("name", "Name", None),
        ("port", "Port", 6),
        ("model", "Model", None),
        ("tps", "t/s", 7),
        ("up", "Up", 7),
    )
    """(key, label, width) of each column, with one column of space at its end. None: a half
    of the width that is left."""

    MIN_FLEX = 7

    def __init__(self, *, id: str | None = None) -> None:
        """Make the table.

        Args:
            id: The widget id.
        """
        super().__init__(cursor_type="row", cell_padding=0, id=id)
        self._rows: list[TableRow] = []
        self._fitted_width = -1
        self._widths: dict[str, int] = {}

    def _flex_widths(self, width: int) -> tuple[int, int]:
        fixed = sum(size for _, _, size in self.COLUMNS if size is not None)
        free = max(2 * self.MIN_FLEX, width - fixed)
        name = max(self.MIN_FLEX, free // 2)
        return name, max(self.MIN_FLEX, free - name)

    def _fit(self, column: str, cell: Text) -> Text:
        # The table has no cell padding (two columns per cell are too many at 100 columns),
        # so each cell is cut one column short of its width, with an ellipsis.
        width = self._widths.get(column, 0)
        if width <= 1 or cell.cell_len < width:
            return cell
        fitted = cell.copy()
        fitted.truncate(width - 1, overflow="ellipsis")
        return fitted

    def _fill(self, width: int, selected: str | None) -> None:
        self.clear(columns=True)
        flex = iter(self._flex_widths(width))
        self._widths = {
            key: size if size is not None else next(flex) for key, _, size in self.COLUMNS
        }
        for key, label, _ in self.COLUMNS:
            self.add_column(Text(label), width=self._widths[key], key=key)
        for key, cells in self._rows:
            columns = [column for column, _, _ in self.COLUMNS]
            fitted = [self._fit(column, cell) for column, cell in zip(columns, cells, strict=True)]
            self.add_row(*fitted, key=key)
        self._fitted_width = width
        if selected is not None:
            self.select_key(selected)

    def on_resize(self, event: events.Resize) -> None:
        """Share the new width between the name and model columns."""
        if event.size.width != self._fitted_width:
            self._fill(event.size.width, self.selected_key)

    @property
    def keys(self) -> list[str]:
        """The keys of the rows, in order."""
        return [key for key, _ in self._rows]

    @property
    def selected_key(self) -> str | None:
        """The key of the row under the cursor, or None when the table is empty."""
        if not self._rows or not self.columns:
            return None
        row = min(max(self.cursor_row, 0), len(self._rows) - 1)
        return self._rows[row][0]

    def select_key(self, key: str) -> None:
        """Move the cursor to a row.

        Args:
            key: The key of the row. Nothing happens when no row has it.
        """
        if key in self.keys:
            self.move_cursor(row=self.keys.index(key))

    def row_cells(self, key: str) -> tuple[Text, ...] | None:
        """The cells of a row as they were given, or None.

        Args:
            key: The key of the row.
        """
        return next((cells for row_key, cells in self._rows if row_key == key), None)

    def set_rows(self, rows: Sequence[TableRow], *, force: bool = False) -> None:
        """Show rows. Only the cells that changed are drawn again.

        Args:
            rows: The rows, in order.
            force: Make all rows again, for example after a theme change.
        """
        old = self._rows
        # Read before the rows change: the cursor row of the old rows names the selection.
        selected = self.selected_key
        self._rows = list(rows)
        if force or [key for key, _ in old] != self.keys or not self.columns:
            if self.is_mounted and self.size.width:
                self._fill(self.size.width, selected)
            return
        for (key, cells), (_, before) in zip(self._rows, old, strict=True):
            for (column, _, _), cell, previous in zip(self.COLUMNS, cells, before, strict=True):
                # Text compares its characters and spans, not its base style; the style
                # changes only with the text here.
                if cell != previous or cell.style != previous.style:
                    self.update_cell(key, column, self._fit(column, cell))


# --- Dialogs ---------------------------------------------------------------------------------

_DIALOG_CSS = """
{name} {
    align: center middle;
}
{name} > Vertical {
    width: 90;
    max-width: 100%;
    height: auto;
    max-height: 100%;
    border: round $primary;
    background: $surface;
    padding: 0 1;
}
{name}.-ascii > Vertical {
    border: ascii $primary;
}
{name} .dialog--title {
    text-style: bold;
    margin-bottom: 1;
}
{name} .dialog--intro {
    color: $text-muted;
}
{name} .dialog--lines {
    height: auto;
    max-height: 20;
    background: $panel;
}
{name} .dialog--buttons {
    height: auto;
    align-horizontal: right;
    margin-top: 1;
}
{name} .dialog--buttons Button {
    margin-left: 1;
}
{name} OptionList {
    height: auto;
    max-height: 16;
}
"""


class _LinesDialog(ModalScreen[str | None]):
    """A title, a short text and lines in a scroll area, with buttons."""

    BUTTONS: ClassVar[tuple[tuple[str, str, str], ...]] = (("enter", "Close", "close"),)
    """(key shown, label, result) of each button."""

    def __init__(self, title: str, intro: Sequence[str], lines: Sequence[str]) -> None:
        super().__init__()
        self._title = title
        self._intro = list(intro)
        self._lines = list(lines)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self._title, classes="dialog--title", markup=False)
            if self._intro:
                yield Static("\n".join(self._intro), classes="dialog--intro", markup=False)
            if self._lines:
                with VerticalScroll(classes="dialog--lines"):
                    yield Static("\n".join(self._lines), markup=False)
            with HorizontalGroup(classes="dialog--buttons"):
                for key, label, result in self.BUTTONS:
                    yield Button(Content(f"[{key.capitalize()}] {label}"), id=f"button-{result}")

    def on_mount(self) -> None:
        self.set_class(is_ascii(self), "-ascii")
        # The last button is Close, so Enter closes and does nothing else.
        self.query(Button).last().focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        result = (event.button.id or "").removeprefix("button-")
        self.answer(result)

    def answer(self, result: str) -> None:
        """Do what a button does. Closes the dialog with the result.

        Args:
            result: The result of the button.
        """
        self.dismiss(None if result == "close" else result)


class StartFailedDialog(_LinesDialog):
    """A start that failed: the reason and the last lines of the log. Returns `log` for l."""

    DEFAULT_CSS = _DIALOG_CSS.replace("{name}", "StartFailedDialog")
    BUTTONS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("l", "View log", "log"),
        ("enter", "Close", "close"),
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("l", "answer('log')", "View log"),
        Binding("escape", "answer('close')", "Close"),
    ]

    def action_answer(self, result: str) -> None:
        """Close the dialog.

        Args:
            result: `log` to open the log, or `close`.
        """
        self.answer(result)


class ConnectionDialog(_LinesDialog):
    """The base URL and the environment variable blocks of a server. `c` copies the URL."""

    DEFAULT_CSS = _DIALOG_CSS.replace("{name}", "ConnectionDialog")
    BUTTONS: ClassVar[tuple[tuple[str, str, str], ...]] = (
        ("c", "Copy URL", "copy"),
        ("enter", "Close", "close"),
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("c", "copy", "Copy URL"),
        Binding("escape", "answer('close')", "Close"),
    ]

    def __init__(self, name: str, base_url: str, lines: Sequence[str]) -> None:
        """Make the dialog.

        Args:
            name: The server name.
            base_url: The OpenAI-compatible base URL.
            lines: The text that `yyama run` prints.
        """
        super().__init__(f"Connect to '{name}'", [], lines)
        self.base_url = base_url

    def answer(self, result: str) -> None:
        """Copy the URL (the dialog stays), or close.

        Args:
            result: `copy` or `close`.
        """
        if result == "copy":
            self.action_copy()
        else:
            super().answer(result)

    def action_copy(self) -> None:
        """Put the base URL on the clipboard of the terminal (OSC 52)."""
        app = app_of(self)
        app.copy_to_clipboard(self.base_url)
        app.notify(f"Copied {self.base_url}", timeout=3, markup=False)

    def action_answer(self, result: str) -> None:
        """Close the dialog.

        Args:
            result: `close`.
        """
        self.answer(result)


@dataclass(frozen=True)
class PickResult:
    """The answer of the profile picker.

    Attributes:
        name: The profile to start.
        replace: True: stop the selected server first (Change profile).
    """

    name: str
    replace: bool


class ProfilePicker(ModalScreen[PickResult | None]):
    """A list of the stopped profiles. Enter starts one; r replaces the selected server."""

    DEFAULT_CSS = _DIALOG_CSS.replace("{name}", "ProfilePicker")

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("r", "replace", "Replace"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, choices: Sequence[tuple[str, str]], replace_from: str | None) -> None:
        """Make the picker.

        Args:
            choices: (profile name, model) of each stopped profile.
            replace_from: The running server that `r` stops first, or None.
        """
        super().__init__()
        self._choices = list(choices)
        self.replace_from = replace_from

    def compose(self) -> ComposeResult:
        """Make the title, the list and the buttons."""
        title = (
            "Start which profile?"
            if self.replace_from is None
            else f"Start which profile? Enter starts it next to '{self.replace_from}'; "
            f"r stops '{self.replace_from}' first."
        )
        with Vertical():
            yield Static(title, classes="dialog--title", markup=False)
            yield OptionList(
                *(Option(Content(f"{name}  ({model})"), id=name) for name, model in self._choices)
            )
            with HorizontalGroup(classes="dialog--buttons"):
                yield Button(Content("[Enter] Start"), id="start", variant="primary")
                if self.replace_from is not None:
                    yield Button(Content(f"[r] Replace '{self.replace_from}'"), id="replace")
                yield Button(Content("[Esc] Cancel"), id="cancel")

    def on_mount(self) -> None:
        """Put the focus in the list."""
        self.set_class(is_ascii(self), "-ascii")
        options = self.query_one(OptionList)
        options.highlighted = 0
        options.focus()

    def _highlighted(self) -> str | None:
        options = self.query_one(OptionList)
        if options.highlighted is None:
            return None
        return options.get_option_at_index(options.highlighted).id

    def _pick(self, replace: bool) -> None:
        name = self._highlighted()
        if name is not None:
            self.dismiss(PickResult(name, replace))

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self._pick(False)

    @on(Button.Pressed, "#start")
    def _start_pressed(self) -> None:
        self._pick(False)

    @on(Button.Pressed, "#replace")
    def _replace_pressed(self) -> None:
        self.action_replace()

    @on(Button.Pressed, "#cancel")
    def _cancel_pressed(self) -> None:
        self.dismiss(None)

    def action_replace(self) -> None:
        """Stop the selected server first, then start the highlighted profile."""
        if self.replace_from is not None:
            self._pick(True)

    def action_cancel(self) -> None:
        """Close with no choice."""
        self.dismiss(None)
