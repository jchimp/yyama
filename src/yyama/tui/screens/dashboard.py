"""The Dashboard tab (PRD 5.1, 5.2): servers, cards, token and load charts, log, actions.

A wide screen has three layouts (`DashboardLayout`, the `dashboard_layout` setting). All of
them use the same widgets: a layout is a class of the screen, and `dashboard.tcss` shows,
hides and sizes the panels for it.

The statistics loop lives here, as one async worker of this screen. The Dashboard is the
first mode of the app and a mode keeps its screen until the app quits, so the worker runs for
the life of the app, also while another tab is open: the charts have no hole after a visit to
another tab. Each tick runs `ServersService.sample_stats()` in a thread; the widgets are
updated only while the Dashboard is the open tab. At quit the screen is removed: the worker
is cancelled, and `on_unmount` ends the waits and the log follower and closes the
statistics.
"""

import asyncio
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import ClassVar

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Container, Horizontal, Vertical
from textual.message import Message
from textual.theme import Theme
from textual.widgets import DataTable, Log, Static

from yyama.core.errors import YyamaError
from yyama.core.schemas import (
    DASHBOARD_LAYOUTS,
    DEFAULT_DASHBOARD_LAYOUT,
    DashboardLayout,
    Profile,
)
from yyama.tui.app_access import app_of
from yyama.tui.context import is_ascii
from yyama.tui.screens.base import NARROW, WIDE, WIDE_MIN_COLUMNS, YyamaScreen
from yyama.tui.screens.dashboard_model import (
    NOT_AVAILABLE,
    DashboardRow,
    RowState,
    SetupStatus,
    build_rows,
    checklist,
    combine_series,
    figures_lines,
    format_rate,
    format_used_of_total,
    profile_key,
)
from yyama.tui.screens.dashboard_widgets import (
    ConnectionDialog,
    HardwarePanel,
    PickResult,
    ProfilePicker,
    ServerTable,
    StartFailedDialog,
    TableRow,
    format_temperature,
    format_watts,
    ram_text,
    vram_total_bytes,
)
from yyama.tui.services.servers import (
    ExternalServer,
    HardwareSample,
    History,
    ServerHistory,
    ServerList,
    StartOutcome,
    StatsSnapshot,
    StopResult,
    connection_lines,
    format_uptime,
)
from yyama.tui.widgets.action_bar import ActionBar
from yyama.tui.widgets.dialogs import ConfirmDialog
from yyama.tui.widgets.glyphs import glyphs_for
from yyama.tui.widgets.line_chart import ChartSeries, LineChart
from yyama.tui.widgets.notice import show_error, show_info, show_warning
from yyama.tui.widgets.sparkline_panel import SparklinePanel, format_percent


@dataclass(frozen=True)
class StartProfileTask:
    """A task from another screen for this tab: start this profile, as the Start action does.

    Send it with `go_to("dashboard", StartProfileTask(...))`.
    """

    name: str
    """The profile name."""


_STATE_COLORS: dict[RowState, str | None] = {
    "ready": "success",
    "loading": "warning",
    "no answer": "error",
    "failed": "error",
    "stopped": None,
    "external": "accent",
}
"""Theme variable of each state. The symbol and the word say the state also without color."""

XWIDE = "-xwide"
"""Class of a screen of 140 columns or more, in the place of `-wide`: the same layout, and the
left column grows too."""

LARGE_LOG = "-log-large"
"""Class of the screen while the log fills the body."""

LAYOUT_CLASSES: dict[DashboardLayout, str] = {"log": "-layout-log", "charts": "-layout-charts"}
"""Class of the screen for each layout that is not the classic one. A narrow screen never has
one: its panels stack in one way only."""

_CARD_TITLES: dict[str, tuple[str, str]] = {
    "card-gen": ("Gen t/s", "Gen"),
    "card-prompt": ("Prompt t/s", "Prompt"),
    "card-cpu": ("CPU", "CPU"),
    "card-ram": ("RAM", "RAM"),
    "card-gpu": ("GPU load", "GPU"),
    "card-vram": ("VRAM", "VRAM"),
    "card-watts": ("GPU watts", "Watts"),
    "card-temp": ("GPU temp", "Temp"),
}
"""The title of each card and its short form, in the order of the screen."""

FULL_TITLE_MIN_COLUMNS = 120
"""Under this width a card next to the servers is 11 columns: `GPU watts` and `GPU temp` would
both be cut to `GPU ...`, so the short titles are used. The value has the unit."""

_EXTRA_CARDS = frozenset({"card-cpu", "card-ram", "card-gpu", "card-vram"})
"""The cards that only the layouts with two rows of cards show."""

_START_READS = frozenset({"sample", "lists", "setup", "layout"})
"""The reads that the Dashboard starts at its mount (see `DashboardScreen.settled`)."""


class DashboardScreen(YyamaScreen):
    """The Dashboard tab: servers, charts, the log of the selected server, and actions."""

    TAB_ID = "dashboard"
    CSS_PATH = "dashboard.tcss"
    # Up and Down move in the server list from the start.
    AUTO_FOCUS = "#servers"
    HELP = (
        "Every profile and every running llama-server, running ones first. Up and Down select "
        "a row; the token chart, the server figures and the log follow the selection. The "
        "charts show the last 5 minutes, one sample per second, while the TUI is open. "
        "Start starts the selected stopped profile and waits until its model is loaded. Stop "
        "stops a server of yyama at once; an external server (one that yyama did not start) "
        "is stopped only after a question. Profile starts another profile, next to the "
        "selected server or in its place. Log shows the log on the whole screen: arrows "
        "and Page Up/Down scroll, f turns the follow on and off, Escape goes back. URL shows "
        "the OpenAI base URL and the environment variables for PowerShell and Bash. Layout "
        "goes to the next layout of a screen of 100 columns or more and stores it: classic "
        "(four cards, the line charts, the log), log (eight cards and the log on half of the "
        "height), charts (eight cards and the line charts; the Log key still shows the log). "
        "Quit does not stop the servers."
    )
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("s", "start", "Start"),
        Binding("x", "stop", "Stop"),
        Binding("p", "change_profile", "Profile"),
        Binding("l", "view_log", "Log"),
        Binding("u", "show_url", "URL"),
        Binding("v", "next_layout", "Layout"),
        Binding("f", "toggle_follow", "Follow"),
        Binding("escape", "close_log", "Back"),
    ]
    # Not ClassVar annotations: Textual declares them without one, and pyright would refuse
    # it. `-xwide` gives the left column a share of a very wide screen; `-short` hides the
    # log panel of a narrow screen first (`l` still shows it).
    HORIZONTAL_BREAKPOINTS = [  # noqa: RUF012
        (0, NARROW),
        (WIDE_MIN_COLUMNS, WIDE),
        (140, XWIDE),
    ]
    VERTICAL_BREAKPOINTS = [(0, "-short"), (34, "-tall")]  # noqa: RUF012

    SAMPLE_SECONDS: ClassVar[float] = 1.0
    """Time between two statistics samples."""
    LIST_EVERY: ClassVar[int] = 5
    """Samples between two reads of the server list (external servers, health, profiles)."""
    LOG_LINES: ClassVar[int] = 200
    """Lines of an existing log that the log panel reads first."""
    LOG_MAX_LINES: ClassVar[int] = 2000
    """Lines that the log panel keeps. `yyama logs` reads the whole file."""
    LOG_RETRY_SECONDS: ClassVar[float] = 1.0
    """Time between two tries to follow a log file that does not exist yet."""

    class LogText(Message):
        """Text of the followed log, sent from the follower thread."""

        def __init__(self, generation: int, text: str) -> None:
            """Make the message.

            Args:
                generation: The follow that read it. The text of an older follow is dropped.
                text: The text, with its line ends.
            """
            super().__init__()
            self.generation = generation
            self.text = text

    def __init__(self) -> None:
        """Make the screen. The data arrives from workers after the mount."""
        super().__init__()
        self._profiles: list[Profile] = []
        self._listing: ServerList | None = None
        self._snapshot: StatsSnapshot | None = None
        self._history = History([], [], {}, {})
        self._setup: SetupStatus | None = None
        self._pending: dict[str, float] = {}
        self._start_cancels: dict[str, threading.Event] = {}
        self._failed: set[str] = set()
        self._rows: list[DashboardRow] = []
        self._selected_key: str | None = None
        self._log_name: str | None = None
        self._log_cancel: threading.Event | None = None
        self._log_generation = 0
        self._log_waiting = False
        """The follow of `_log_name` ended because its log file did not exist (yet)."""
        self._log_retry_at = 0.0
        self._listing_busy = False
        self._setup_busy = False
        self._ended_reads: set[str] = set()
        """The reads (`_START_READS`) that ended once, with a result or an error."""
        self._layout: DashboardLayout = DEFAULT_DASHBOARD_LAYOUT
        self._layout_changes = 0
        """Presses of the Layout key. A read that began before a press must not undo it."""
        self._layout_saving = False
        self._action_states: tuple[bool | None, ...] = ()
        self._texts: dict[str, str] = {}
        self._ending = False

    # --- Build -------------------------------------------------------------------------------

    def compose_body(self) -> ComposeResult:
        """Make the panels: servers and cards, charts (tokens and hardware), and the log.

        Every layout has all the panels and all the cards; `dashboard.tcss` hides some.
        """
        with Container(id="dash"):
            with Container(id="top"):
                with Vertical(id="servers-panel", classes="panel"):
                    yield ServerTable(id="servers")
                    yield ActionBar("s", "x", "p", "l", "u", id="actions")
                with Horizontal(id="cards"):
                    for card_id, format_value in self._card_formats():
                        card = SparklinePanel("", format_value=format_value, id=card_id)
                        card.add_class("panel", "card")
                        # The classic layout has no room for these: the hardware panel has
                        # their values.
                        card.set_class(card_id in _EXTRA_CARDS, "card-extra")
                        card.border_title = _CARD_TITLES[card_id][0]
                        yield card
            with Container(id="charts"):
                with Vertical(id="tokens-panel", classes="panel"):
                    yield LineChart(unit="t/s", id="tokens")
                    yield Static("", id="tokens-empty", markup=False)
                    yield Static("", id="figures", markup=False)
                yield HardwarePanel(id="hardware-panel", classes="panel")
            with Vertical(id="log-panel", classes="panel"):
                yield Log(id="log", max_lines=self.LOG_MAX_LINES, highlight=False)

    def on_mount(self) -> None:
        """Start the statistics loop and read the lists."""
        self.query_one("#servers-panel").border_title = "Servers"
        self.query_one("#log-panel").border_title = "Log"
        app = app_of(self)
        app.mode_change_signal.subscribe(self, self._on_mode_change)
        app.theme_changed_signal.subscribe(self, self._on_theme_changed)
        self.transfers.finished.subscribe(self, self._on_transfer_finished)
        self.run_worker(self._sample_loop(), group="sample", description="statistics loop")
        self._read_lists()
        self._read_setup()
        self._read_layout()
        self._render_all()

    def on_unmount(self) -> None:
        """End the waits and the follow (the servers go on), and close the statistics."""
        self._ending = True
        for cancel in self._start_cancels.values():
            cancel.set()
        if self._log_cancel is not None:
            self._log_cancel.set()
        self.services.servers.close()

    @property
    def settled(self) -> bool:
        """True when the reads of the start have ended: first sample, lists and setup.

        A read that failed has ended too: its error is shown, and nothing more comes.

        The tests of every tab wait for this before they begin, because the Dashboard is the
        first tab and its start work would run at the same time as their own first steps.
        """
        return self._ended_reads >= _START_READS and not self._listing_busy and not self._setup_busy

    # --- Data --------------------------------------------------------------------------------

    def _alive(self) -> bool:
        # A worker can end while the app quits: the widgets are then being removed.
        return not self._ending and not self._pruning and self.is_attached

    def _is_open(self) -> bool:
        return self._alive() and app_of(self).current_mode == self.TAB_ID

    async def _sample_loop(self) -> None:
        servers = self.services.servers

        def sample() -> tuple[StatsSnapshot, History]:
            return servers.sample_stats(), servers.stats_history()

        error_shown = False
        tick = 0
        while not self._ending:
            begin = time.monotonic()
            try:
                snapshot, history = await asyncio.to_thread(sample)
            except YyamaError as error:
                if self._ending:
                    return
                # One message, not one per second, until the samples work again.
                if not error_shown:
                    show_error(self, error, title="Statistics")
                error_shown = True
                self._ended_reads.add("sample")
            else:
                if not self._alive():
                    return
                error_shown = False
                self._snapshot, self._history = snapshot, history
                self._ended_reads.add("sample")
                # On another tab a tick only adds to the history (one call in a thread):
                # no list read, no redraw. A return to the tab reads and draws everything.
                if self._is_open():
                    if self._servers_changed(snapshot):
                        self._read_lists()
                    self._render_all()
            tick += 1
            if tick % self.LIST_EVERY == 0 and self._is_open():
                self._read_lists()
            await asyncio.sleep(max(0.0, self.SAMPLE_SECONDS - (time.monotonic() - begin)))

    def _servers_changed(self, snapshot: StatsSnapshot) -> bool:
        if self._listing is None:
            return False
        listed = {item.record.name for item in self._listing.managed}
        return listed != {item.name for item in snapshot.servers}

    def _read_lists(self) -> None:
        if self._listing_busy or not self._is_open():
            return
        self._listing_busy = True
        servers = self.services.servers
        profiles = self.services.profiles

        def work() -> tuple[ServerList, list[Profile]]:
            return servers.list_servers(), [row.profile for row in profiles.list_profiles().rows]

        def failed(error: YyamaError) -> None:
            self._listing_busy = False
            self._ended_reads.add("lists")
            show_error(self, error)

        self.run_blocking(work, self._show_lists, on_error=failed, group="lists")

    def _show_lists(self, result: tuple[ServerList, list[Profile]]) -> None:
        self._listing_busy = False
        self._ended_reads.add("lists")
        self._listing, self._profiles = result
        for line in self._listing.pruned:
            show_info(self, line)
        if self._setup is not None and self._setup.has_profile != bool(self._profiles):
            self._read_setup()
        self._render_all()

    def _read_setup(self) -> None:
        if not self._is_open():
            return
        # A newer read replaces one that runs; the handler of the newest always runs and ends
        # the busy state (`run_blocking`).
        self._setup_busy = True
        services = self.services

        def work() -> SetupStatus:
            return SetupStatus(
                has_install=bool(services.installs.list_installs().installs),
                has_model=any(
                    entry.model.kind == "model" and not entry.missing
                    for entry in services.files.list_files()
                ),
                has_profile=bool(services.profiles.list_profiles().rows),
            )

        def show(status: SetupStatus) -> None:
            self._setup = status
            self._setup_busy = False
            self._ended_reads.add("setup")
            self._render_all()

        def failed(error: YyamaError) -> None:
            # A read that fails leaves the general text; it is not an error to show here.
            del error
            self._setup_busy = False
            self._ended_reads.add("setup")

        self.run_blocking(work, show, on_error=failed, group="setup")

    def _read_layout(self) -> None:
        changes = self._layout_changes

        def show(layout: DashboardLayout) -> None:
            self._ended_reads.add("layout")
            # A press of the Layout key during the read is newer than what the file had.
            if changes == self._layout_changes and not self._layout_saving:
                self._layout = layout
                self._apply_layout()

        def failed(error: YyamaError) -> None:
            self._ended_reads.add("layout")
            show_error(self, error, title="Dashboard layout")

        self.run_blocking(
            self.services.settings.dashboard_layout, show, on_error=failed, group="layout"
        )

    def _apply_layout(self) -> None:
        # In Python and not as `.-wide.-layout-log` in the CSS: one class per rule keeps the
        # rules of a layout as strong as the rules of the large log, which come after them.
        wide = self.size.width >= WIDE_MIN_COLUMNS
        for layout, name in LAYOUT_CLASSES.items():
            self.set_class(wide and layout == self._layout, name)

    def _apply_card_titles(self) -> None:
        # A narrow screen has the cards over its full width: the titles fit there.
        short = WIDE_MIN_COLUMNS <= self.size.width < FULL_TITLE_MIN_COLUMNS
        for card_id, titles in _CARD_TITLES.items():
            self.query_one(f"#{card_id}").border_title = titles[1 if short else 0]

    def on_resize(self, event: events.Resize) -> None:
        """Use the layout only while the screen is wide, and card titles that fit.

        Args:
            event: The resize event.
        """
        del event
        self._apply_layout()
        self._apply_card_titles()

    def _store_layout(self) -> None:
        # One write at a time, so that the last choice is the last write.
        if self._layout_saving:
            return
        layout = self._layout
        settings = self.services.settings
        self._layout_saving = True

        def done(result: None) -> None:
            del result
            self._layout_saving = False
            if self._layout != layout:
                self._store_layout()

        def failed(error: YyamaError) -> None:
            self._layout_saving = False
            show_error(self, error, title="Dashboard layout")

        self.run_blocking(
            lambda: settings.set_dashboard_layout(layout),
            done,
            on_error=failed,
            group="layout-save",
            exclusive=False,
        )

    def _on_transfer_finished(self, data: object) -> None:
        del data
        # An install or a pull that ends makes the checklist shorter.
        self._read_setup()

    def _on_mode_change(self, mode: str) -> None:
        if mode == self.TAB_ID:
            self._read_lists()
            self._read_setup()
            # The Settings tab can have changed it.
            self._read_layout()
            self._render_all()
            self._follow(self._log_target(self._selected_row()), force=True)
        else:
            # Nobody sees the log on another tab; the follow starts again on return.
            self._stop_follow()

    def _on_theme_changed(self, theme: Theme) -> None:
        del theme
        # On another tab the next draw makes the cells again with the new colors.
        if self._is_open():
            self._render_table(force=True)

    # --- Rows and selection ------------------------------------------------------------------

    def _selected_row(self) -> DashboardRow | None:
        return next((row for row in self._rows if row.key == self._selected_key), None)

    def _state_cell(self, row: DashboardRow) -> Text:
        glyphs = glyphs_for(self)
        symbol = {
            "ready": glyphs.running,
            "loading": glyphs.running,
            "no answer": glyphs.problem,
            "failed": glyphs.problem,
            "stopped": glyphs.stopped,
            "external": glyphs.external,
        }[row.state]
        variable = _STATE_COLORS[row.state]
        # The color comes from the theme at draw time; no color value is written here.
        style = "" if variable is None else app_of(self).theme_variables.get(variable, "")
        return Text(f"{symbol} {row.state}", style=style, no_wrap=True)

    def _cells(self, row: DashboardRow) -> tuple[Text, ...]:
        if row.loading_seconds is not None:
            # A start that waits shows the time of the wait in the uptime column.
            up = format_uptime(row.loading_seconds)
        elif row.uptime_seconds is not None:
            up = format_uptime(row.uptime_seconds)
        else:
            up = NOT_AVAILABLE if row.is_running else ""
        values = (
            row.name,
            "" if row.port is None else str(row.port),
            row.model or "",
            format_rate(row.generated_tps) if row.is_running else "",
            up,
        )
        texts = tuple(Text(value, no_wrap=True, overflow="ellipsis") for value in values)
        return (self._state_cell(row), *texts)

    def _render_table(self, *, force: bool = False) -> None:
        self._rows = build_rows(
            self._profiles,
            self._listing,
            self._snapshot,
            self._pending,
            self._failed,
            datetime.now(UTC),
            time.monotonic(),
        )
        table = self.query_one(ServerTable)
        rows: list[TableRow] = [(row.key, self._cells(row)) for row in self._rows]
        table.set_rows(rows, force=force)
        # The cursor is the selection. A rebuild keeps it on the same key; when that row is
        # gone (an external server ended) it stays at the same place.
        self._set_selection(table.selected_key)

    def _render_all(self) -> None:
        # Widgets of a tab that is not shown are not drawn: the return to the tab draws.
        if not self._is_open():
            return
        self._render_table()
        self._render_details()
        self._refresh_actions()
        self._retry_follow()

    def _retry_follow(self) -> None:
        # A profile that never ran has no log file. Its file appears when its server starts,
        # with no change of the selection, so the follow is tried again (one file check).
        if not self._log_waiting or self._log_name is None or not self._is_open():
            return
        now = time.monotonic()
        if now >= self._log_retry_at:
            self._log_retry_at = now + self.LOG_RETRY_SECONDS
            self._follow(self._log_name, force=True, retry=True)

    def _refresh_actions(self) -> None:
        # The footer is built again at each `refresh_bindings()`; once per second that is
        # most of the cost of a redraw. So it runs only when an action changes its state.
        states = tuple(
            self.check_action(name, ())
            for name in ("start", "stop", "change_profile", "view_log", "show_url")
        )
        if states != self._action_states:
            self._action_states = states
            self.refresh_bindings()

    @on(DataTable.RowHighlighted, "#servers")
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        # The cursor now, not the row of the event: a rebuild of the table sends a message
        # for row 0 before the cursor returns to the selected row.
        self._set_selection(self.query_one(ServerTable).selected_key)

    def _set_selection(self, key: str | None) -> None:
        if key == self._selected_key or not self._alive():
            return
        self._selected_key = key
        self._render_details()
        self._follow(self._log_target(self._selected_row()))
        self._refresh_actions()

    def _select(self, key: str) -> None:
        self._render_table()
        self.query_one(ServerTable).select_key(key)
        self._set_selection(key)

    # --- Cards, charts and figures -----------------------------------------------------------

    def _card_formats(self) -> list[tuple[str, Callable[[float], str]]]:
        """(id, text of a value) of each card, in the order of the screen."""
        return [
            ("card-gen", format_rate),
            ("card-prompt", format_rate),
            ("card-cpu", format_percent),
            ("card-ram", self._ram_text),
            ("card-gpu", format_percent),
            ("card-vram", self._vram_text),
            ("card-watts", format_watts),
            ("card-temp", lambda value: format_temperature(value, is_ascii(self))),
        ]

    def _hardware(self) -> HardwareSample | None:
        return None if self._snapshot is None else self._snapshot.hardware

    def _ram_text(self, value: float) -> str:
        return ram_text(self._hardware(), value)

    def _vram_text(self, value: float) -> str:
        return format_used_of_total(value, vram_total_bytes(self._hardware()))

    def _render_cards(self, tokens: ServerHistory | None) -> None:
        def show(card_id: str, values: Sequence[float | None]) -> None:
            self.query_one(f"#{card_id}", SparklinePanel).update_values(values)

        # No server selected, or one with no statistics: the token cards say `n/a`.
        show("card-gen", tokens.generated_tokens_per_second if tokens else [])
        show("card-prompt", tokens.prompt_tokens_per_second if tokens else [])
        show("card-cpu", self._history.cpu_percent)
        show("card-ram", self._history.ram_percent)
        # One card for all GPUs: the busiest, the memory and the power of all together, and
        # the hottest.
        gpus = list(self._history.gpus.values())
        show("card-gpu", combine_series([gpu.load_percent for gpu in gpus], max))
        show("card-vram", combine_series([gpu.vram_used_bytes for gpu in gpus], sum))
        show("card-watts", combine_series([gpu.power_w for gpu in gpus], sum))
        show("card-temp", combine_series([gpu.temperature_c for gpu in gpus], max))

    def _render_details(self) -> None:
        row = self._selected_row()
        chart = self.query_one("#tokens", LineChart)
        empty = self.query_one("#tokens-empty", Static)
        panel = self.query_one("#tokens-panel")
        history: ServerHistory | None = None
        if row is not None and row.kind == "server" and row.state != "loading":
            panel.border_title = f"Tokens per second: {row.name}"
            history = self._history.servers.get(row.name)
            chart.set_series(
                [
                    ChartSeries("gen", history.generated_tokens_per_second if history else []),
                    ChartSeries("prompt", history.prompt_tokens_per_second if history else []),
                ]
            )
            chart.display = True
            empty.display = False
        else:
            panel.border_title = "Tokens per second"
            chart.display = False
            empty.display = True
            self._set_text("#tokens-empty", self._empty_text(row))
        self._set_text("#figures", "\n".join(figures_lines(row)))
        self._render_cards(history)
        if self._snapshot is not None:
            self.query_one(HardwarePanel).show(self._snapshot.hardware, self._history)

    def _set_text(self, selector: str, text: str) -> None:
        # An update of a Static of auto height lays out the screen again: only on a change.
        if self._texts.get(selector) != text:
            self._texts[selector] = text
            self.query_one(selector, Static).update(text)

    def _empty_text(self, row: DashboardRow | None) -> str:
        setup = self._setup
        running = any(item.is_running for item in self._rows)
        if setup is not None and not setup.complete and not running:
            glyphs = glyphs_for(self)
            lines = ["Before a server can start, this machine needs:", ""]
            lines += [
                f"{glyphs.ok if item.done else glyphs.problem} {item.text}"
                for item in checklist(setup)
            ]
            lines += ["", "Then select the profile in the list and press s."]
            return "\n".join(lines)
        if row is not None and row.state == "loading":
            return f"'{row.name}' loads its model. The chart starts when it is ready."
        if row is not None and row.kind == "external":
            return "yyama did not start this server, so it has no token statistics."
        if not running:
            return "No server is running. Select a profile and press s to start it."
        return "This profile is not running. Select a running server to see its chart."

    # --- Log ---------------------------------------------------------------------------------

    @staticmethod
    def _log_target(row: DashboardRow | None) -> str | None:
        return None if row is None else row.profile_name

    def _stop_follow(self) -> None:
        if self._log_cancel is not None:
            self._log_cancel.set()
            self._log_cancel = None
        self._log_generation += 1

    def _log_title(self) -> str:
        name = self._log_name
        title = "Log" if name is None else f"Log: {name}"
        if self.has_class(LARGE_LOG):
            follow = "following" if self.query_one("#log", Log).auto_scroll else "paused"
            title += f"  ({follow}; f follow on/off, Esc back)"
        return title

    def _follow(self, name: str | None, *, force: bool = False, retry: bool = False) -> None:
        if name == self._log_name and not force and self._log_cancel is not None:
            return
        self._stop_follow()
        self._log_name = name
        log = self.query_one("#log", Log)
        if not retry:
            # A retry keeps the "no log" text until the first text of the file arrives.
            log.clear()
            self._log_waiting = False
            self._log_retry_at = time.monotonic() + self.LOG_RETRY_SECONDS
        self.query_one("#log-panel").border_title = self._log_title()
        if name is None:
            row = self._selected_row()
            if row is not None and row.kind == "external":
                log.write_line("yyama did not start this server, so its log is not known.")
            return
        if not self._is_open():
            return
        cancel = threading.Event()
        self._log_cancel = cancel
        generation = self._log_generation
        servers = self.services.servers

        def on_text(text: str) -> None:
            # Runs in the follower thread; post_message is safe from any thread.
            self.post_message(self.LogText(generation, text))

        def failed(error: YyamaError) -> None:
            if generation != self._log_generation:
                return
            # The follow ended; the next ticks try again until the file exists.
            self._log_cancel = None
            if not self._log_waiting:
                self._log_waiting = True
                log.write_line(error.message)

        self.run_blocking(
            lambda: servers.follow_log(name, self.LOG_LINES, on_text, cancel),
            lambda _: None,
            on_error=failed,
            # Not exclusive: a new follow must not cancel the worker of the one before
            # before it starts. The event ends the old follow; its text is dropped.
            group="log",
            exclusive=False,
        )

    @on(LogText)
    def _log_text(self, event: LogText) -> None:
        if event.generation == self._log_generation:
            log = self.query_one("#log", Log)
            if self._log_waiting:
                # The file exists now: its text replaces the "no log" message.
                self._log_waiting = False
                log.clear()
            log.write(event.text)

    # --- Actions -----------------------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Enable each action for the selected row; hide the log keys outside the large log.

        Args:
            action: The action name.
            parameters: The action parameters.
        """
        large = self.has_class(LARGE_LOG)
        row = self._selected_row()
        if action in ("toggle_follow", "close_log"):
            return large
        if action == "view_log":
            return True if large or self._log_target(row) is not None else None
        if large and action in ("start", "stop", "change_profile", "show_url", "next_layout"):
            return False
        if action == "start":
            return True if row is not None and row.kind == "profile" else None
        if action == "stop":
            return True if row is not None and row.kind in ("server", "external") else None
        if action == "change_profile":
            return True if any(item.kind == "profile" for item in self._rows) else None
        if action == "show_url":
            return True if row is not None and row.managed is not None else None
        return True

    def on_task(self, task: object) -> None:
        """Start a profile for the Profiles tab (`StartProfileTask`).

        Args:
            task: The task.
        """
        if isinstance(task, StartProfileTask):
            self.begin_start(task.name)

    def action_start(self) -> None:
        """Start the selected stopped profile."""
        row = self._selected_row()
        if row is not None and row.kind == "profile":
            self.begin_start(row.name)

    def begin_start(self, name: str) -> None:
        """Start a profile and wait in a worker until it is ready.

        The row shows `loading` with the time of the wait. A failure opens a dialog with the
        last lines of the log.

        Args:
            name: The profile name.
        """
        if name in self._pending:
            show_info(self, f"'{name}' is starting already.")
            return
        if self.transfers.active("move") is not None:
            # A server that starts now would open files that are being moved away.
            show_error(
                self,
                YyamaError(
                    "The files are being moved to a new folder.",
                    "Start the server when the move has ended.",
                ),
            )
            return
        cancel = threading.Event()
        self._pending[name] = time.monotonic()
        self._start_cancels[name] = cancel
        self._failed.discard(name)
        self._select(profile_key(name))
        show_info(self, f"Starting '{name}'. It shows as loading until its model is loaded.")
        servers = self.services.servers
        self.run_blocking(
            lambda: servers.start(name, cancel),
            partial(self._start_done, name, cancel),
            on_error=partial(self._start_error, name, cancel),
            group=f"start:{name}",
        )
        self._render_all()

    def _end_wait(self, name: str, cancel: threading.Event) -> bool:
        """Forget a wait. Returns True when its result must be shown."""
        if self._start_cancels.get(name) is cancel:
            del self._start_cancels[name]
            self._pending.pop(name, None)
        # Cancelled: the user stopped the server, or the app quits. The end of the process
        # is then the wanted result and not a failed start.
        return not cancel.is_set() and not self._ending

    def _start_done(self, name: str, cancel: threading.Event, outcome: StartOutcome) -> None:
        if self._end_wait(name, cancel):
            for warning in outcome.warnings:
                show_warning(self, warning)
            if outcome.status == "ready":
                seconds = outcome.elapsed_seconds or 0.0
                show_info(self, f"'{name}' is ready at {outcome.url} (loaded in {seconds:.1f} s).")
            elif outcome.status == "already-running":
                show_info(self, f"'{name}' runs already at {outcome.url}. Nothing was started.")
            elif outcome.status == "timeout":
                show_warning(
                    self,
                    f"'{name}' was not ready after {outcome.elapsed_seconds or 0:.0f} s. It was "
                    "NOT stopped and can still be loading. Stop it with x.",
                )
            elif outcome.status == "exited":
                self._failed.add(name)
                code = "" if outcome.exit_code is None else f" (exit code {outcome.exit_code})"
                intro = [] if outcome.log_file is None else [f"Last lines of {outcome.log_file}:"]
                self._show_failure(
                    name, f"'{name}' stopped before it was ready{code}.", intro, outcome.log_tail
                )
        self._read_lists()
        self._render_all()

    def _start_error(self, name: str, cancel: threading.Event, error: YyamaError) -> None:
        if self._end_wait(name, cancel):
            self._failed.add(name)
            intro = [error.message] + ([error.hint] if error.hint else [])
            self._show_failure(name, f"Could not start '{name}'.", intro, ())
        self._read_lists()
        self._render_all()

    def _show_failure(
        self, name: str, title: str, intro: list[str], lines: tuple[str, ...]
    ) -> None:
        def closed(result: str | None) -> None:
            if result == "log":
                self._select(profile_key(name))
                self.action_view_log()

        app_of(self).push_screen(StartFailedDialog(title, intro, lines), closed)

    def action_stop(self) -> None:
        """Stop the selected server. An external server is stopped only after a question."""
        row = self._selected_row()
        if row is None:
            return
        if row.kind == "server":
            self.stop_managed(row.name)
        elif row.kind == "external" and row.external is not None:
            self._ask_stop_external(row.external)

    def stop_managed(self, name: str, then_start: str | None = None) -> None:
        """Stop a server of yyama with no question, as `yyama stop` does.

        Args:
            name: The server name.
            then_start: A profile to start when the stop worked (Change profile).
        """
        cancel = self._start_cancels.get(name)
        if cancel is not None:
            # Ends the wait of a start that loads; the stop ends the server.
            cancel.set()
        show_info(self, f"Stopping '{name}'.")
        servers = self.services.servers
        self.run_blocking(
            lambda: servers.stop(name), partial(self._stopped, then_start), group=f"stop:{name}"
        )

    def _stopped(self, then_start: str | None, result: StopResult) -> None:
        if result.status == "stopped":
            note = " It did not end on request and was killed." if result.forced else ""
            show_info(self, f"Stopped '{result.name}'.{note}")
        elif result.status == "not-running":
            show_info(self, f"'{result.name}' did not run any more. Its record was removed.")
        else:
            # Nothing was killed, so another server must not start on top of it.
            show_warning(self, f"'{result.name}' was not stopped. {result.detail}")
            then_start = None
        self._read_lists()
        if then_start is not None:
            self.begin_start(then_start)

    def _ask_stop_external(self, server: ExternalServer) -> None:
        port = NOT_AVAILABLE if server.port is None else str(server.port)
        detail = (
            f"yyama did not start this server. Port {port}, model "
            f"{server.model or NOT_AVAILABLE}, program {server.exe or NOT_AVAILABLE}. Requests "
            "that run now are cut off."
        )

        def answered(confirmed: bool | None) -> None:
            if not confirmed:
                return
            servers = self.services.servers
            self.run_blocking(
                lambda: servers.stop_external(server),
                self._external_stopped,
                group="stop-external",
            )

        app_of(self).push_screen(
            ConfirmDialog(
                f"Stop the external llama-server with the PID {server.pid}?",
                detail=detail,
                yes_label="Stop",
            ),
            answered,
        )

    def _external_stopped(self, result: StopResult) -> None:
        show_info(self, result.detail)
        self._read_lists()

    def action_change_profile(self) -> None:
        """Pick a stopped profile and start it, next to the selected server or in its place."""
        choices = [(row.name, row.model or "") for row in self._rows if row.kind == "profile"]
        if not choices:
            return
        row = self._selected_row()
        replace_from = row.name if row is not None and row.kind == "server" else None

        def picked(result: PickResult | None) -> None:
            if result is None:
                return
            if result.replace and replace_from is not None:
                self.stop_managed(replace_from, then_start=result.name)
            else:
                self.begin_start(result.name)

        app_of(self).push_screen(ProfilePicker(choices, replace_from), picked)

    def action_view_log(self) -> None:
        """Show the log on the whole body, or go back to the panels."""
        if self.has_class(LARGE_LOG):
            self.action_close_log()
            return
        if self._log_target(self._selected_row()) is None:
            return
        self.add_class(LARGE_LOG)
        self.query_one("#log", Log).focus()
        self.query_one("#log-panel").border_title = self._log_title()
        self.refresh_bindings()

    def action_close_log(self) -> None:
        """Go back from the large log to the panels, following the log again."""
        if not self.has_class(LARGE_LOG):
            return
        self.remove_class(LARGE_LOG)
        log = self.query_one("#log", Log)
        if not log.auto_scroll:
            log.auto_scroll = True
            log.scroll_end(animate=False)
        self.query_one("#log-panel").border_title = self._log_title()
        self.query_one(ServerTable).focus()
        self.refresh_bindings()

    def action_toggle_follow(self) -> None:
        """Follow the end of the log, or keep the view where it is."""
        log = self.query_one("#log", Log)
        log.auto_scroll = not log.auto_scroll
        if log.auto_scroll:
            log.scroll_end(animate=False)
        self.query_one("#log-panel").border_title = self._log_title()

    def action_next_layout(self) -> None:
        """Go to the next layout, and store it in `config.toml`."""
        if self.has_class(LARGE_LOG):
            return
        names = DASHBOARD_LAYOUTS
        self._layout = names[(names.index(self._layout) + 1) % len(names)]
        self._layout_changes += 1
        self._apply_layout()
        self._store_layout()
        if self.has_class(NARROW):
            # Nothing on the screen changes, so the key must say what it did.
            show_info(
                self,
                f"Dashboard layout: {self._layout}. It shows on a screen of "
                f"{WIDE_MIN_COLUMNS} columns or more.",
            )

    def action_show_url(self) -> None:
        """Show the OpenAI base URL and the environment variables of the selected server."""
        row = self._selected_row()
        if row is None or row.managed is None:
            return
        record = row.managed.record
        app_of(self).push_screen(
            ConnectionDialog(
                row.name, row.managed.base_url, connection_lines(record.host, record.port)
            )
        )
