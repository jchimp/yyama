"""The bar under every screen that shows the pulls and installs that run (PRD 5.3).

It is part of the frame that `YyamaScreen` builds; a screen does not add it. It shows only a
spinner and a short message per transfer. The full progress is on the Hugging Face and
llama.cpp tabs, and `Ctrl+X` in the footer cancels.
"""

from textual.app import ComposeResult
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Static

from yyama.tui.context import find_context
from yyama.tui.transfers import TRANSFER_KINDS, ActiveTransfer, TransferKind, TransferManager
from yyama.tui.widgets.glyphs import Glyphs, glyphs_for

SPIN_SECONDS = 0.1
"""Time between two frames of the spinner."""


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


def transfer_message(active: ActiveTransfer) -> str:
    """Return the short message of a transfer, for example `Downloading smol...`.

    Args:
        active: The transfer.
    """
    working = "Moving" if active.kind == "move" else "Downloading"
    verb = "Cancelling" if active.cancelling else working
    return f"{verb} {active.label}..."


class _TransferRow(Static):
    """One transfer: a spinner and a short message."""

    def __init__(self, kind: TransferKind) -> None:
        super().__init__("", id=f"transfer-{kind}", classes="transfer-row", markup=False)
        self.kind: TransferKind = kind
        self._active: ActiveTransfer | None = None

    def show(self, active: ActiveTransfer | None, frame: str) -> None:
        self._active = active
        self.display = active is not None
        if active is not None:
            self.update(f"{frame} {transfer_message(active)}")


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
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    """

    def __init__(self, manager: TransferManager | None = None) -> None:
        """Make the bar.

        Args:
            manager: The transfers to show. None takes the manager of the yyama app.
        """
        super().__init__(classes="-idle")
        self._manager = manager
        self._frame = 0
        self._spin_timer: Timer | None = None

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
        # Paused while idle, so an app with no transfer does not redraw ten times a second.
        self._spin_timer = self.set_interval(SPIN_SECONDS, self._spin, pause=True)
        self.refresh_state()

    def _on_changed(self, data: None) -> None:
        del data
        self.refresh_state()

    def _spin(self) -> None:
        self._frame += 1
        self.refresh_state()

    def refresh_state(self) -> None:
        """Draw the transfers as they are now."""
        manager = self._transfers()
        glyphs: Glyphs = glyphs_for(self)
        frame = glyphs.spinner[self._frame % len(glyphs.spinner)]
        any_active = False
        for row in self.query(_TransferRow):
            active = None if manager is None else manager.active(row.kind)
            row.show(active, frame)
            any_active = any_active or active is not None
        self.set_class(not any_active, "-idle")
        if self._spin_timer is not None:
            if any_active:
                self._spin_timer.resume()
            else:
                self._spin_timer.pause()
