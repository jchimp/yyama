"""The bar under every screen that shows the pulls and installs that run (PRD 5.3).

It is part of the frame that `YyamaScreen` builds; a screen does not add it.
"""

from textual import on
from textual.app import ComposeResult
from textual.containers import HorizontalGroup
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Button, Static

from yyama.tui.context import find_context
from yyama.tui.transfers import (
    TRANSFER_KINDS,
    ActiveTransfer,
    TransferKind,
    TransferManager,
    describe_transfer,
)
from yyama.tui.widgets.glyphs import Glyphs, glyphs_for

BAR_WIDTH = 20


def progress_bar_text(fraction: float | None, width: int, glyphs: Glyphs) -> str:
    """Draw a progress bar of a fixed width, for example `######--------`.

    Args:
        fraction: The part that is done, 0 to 1, or None when not known.
        width: The number of characters.
        glyphs: The characters to use.
    """
    if fraction is None:
        return glyphs.bar_left * width
    done = round(fraction * width)
    return glyphs.bar_done * done + glyphs.bar_left * (width - done)


class _TransferRow(HorizontalGroup):
    """One transfer: its text, a bar, and a Cancel button."""

    def __init__(self, kind: TransferKind) -> None:
        super().__init__(id=f"transfer-{kind}", classes="transfer-row")
        self.kind: TransferKind = kind

    def compose(self) -> ComposeResult:
        yield Static("", classes="transfer-bar--bar", markup=False)
        yield Static("", classes="transfer-bar--text", markup=False)
        yield Button(Content("Cancel"), compact=True, classes="transfer-bar--cancel")

    def show(self, active: ActiveTransfer | None) -> None:
        self.display = active is not None
        if active is None:
            return
        fraction = None if active.progress is None else active.progress.fraction
        self.query_one(".transfer-bar--bar", Static).update(
            progress_bar_text(fraction, BAR_WIDTH, glyphs_for(self))
        )
        self.query_one(".transfer-bar--text", Static).update(describe_transfer(active))
        self.query_one(Button).disabled = active.cancelling


class TransferBar(Widget):
    """One line per transfer that runs. Hidden while nothing runs."""

    DEFAULT_CSS = """
    TransferBar {
        height: auto;
        background: $panel;
        padding: 0 1;
    }
    TransferBar.-idle {
        display: none;
    }
    TransferBar .transfer-row {
        height: 1;
    }
    TransferBar .transfer-bar--bar {
        width: auto;
        margin-right: 1;
        color: $accent;
    }
    TransferBar .transfer-bar--text {
        width: 1fr;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    TransferBar .transfer-bar--cancel {
        width: auto;
        min-width: 0;
        margin-left: 1;
    }
    """

    def __init__(self, manager: TransferManager | None = None) -> None:
        """Make the bar.

        Args:
            manager: The transfers to show. None takes the manager of the yyama app.
        """
        super().__init__(classes="-idle")
        self._manager = manager

    def compose(self) -> ComposeResult:
        """Make one hidden row per kind of transfer."""
        for kind in TRANSFER_KINDS:
            yield _TransferRow(kind)

    def _transfers(self) -> TransferManager | None:
        if self._manager is not None:
            return self._manager
        context = find_context(self)
        return None if context is None else context.transfers

    def on_mount(self) -> None:
        """Follow the transfers."""
        manager = self._transfers()
        if manager is not None:
            manager.changed.subscribe(self, self._on_changed)
        self.refresh_state()

    def _on_changed(self, data: None) -> None:
        del data
        self.refresh_state()

    def refresh_state(self) -> None:
        """Draw the transfers as they are now."""
        manager = self._transfers()
        any_active = False
        for row in self.query(_TransferRow):
            active = None if manager is None else manager.active(row.kind)
            row.show(active)
            any_active = any_active or active is not None
        self.set_class(not any_active, "-idle")

    @on(Button.Pressed, ".transfer-bar--cancel")
    def _cancel(self, event: Button.Pressed) -> None:
        event.stop()
        manager = self._transfers()
        row = event.button.parent
        if manager is not None and isinstance(row, _TransferRow):
            manager.cancel(row.kind)
