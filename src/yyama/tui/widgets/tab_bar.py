"""The tab bar at the top of every screen. A click on a tab opens it, as its number key does.

The open tab is marked with brackets, `[1 Dashboard]`, and not only with color, so it is
visible with `NO_COLOR`.
"""

from textual import events
from textual.app import ComposeResult
from textual.containers import HorizontalGroup
from textual.message import Message
from textual.widgets import Static

from yyama.tui.tabs import TABS, TabId, TabSpec


class TabLabel(Static):
    """One tab of the bar."""

    def __init__(self, spec: TabSpec, active: bool) -> None:
        text = f"[{spec.key} {spec.title}]" if active else f" {spec.key} {spec.title} "
        super().__init__(
            text, id=f"tab-{spec.id}", classes="-active" if active else "", markup=False
        )
        self.tab_id: TabId = spec.id

    def on_click(self, event: events.Click) -> None:
        """Ask the screen to open this tab."""
        event.stop()
        self.post_message(TabBar.Chosen(self.tab_id))


class TabBar(HorizontalGroup):
    """The six tabs, with one marked as open."""

    DEFAULT_CSS = """
    TabBar {
        height: 1;
        background: $panel;
    }
    TabBar > TabLabel {
        width: auto;
        padding: 0 0;
        color: $text-muted;
    }
    TabBar > TabLabel:hover {
        color: $text;
        background: $boost;
    }
    TabBar > TabLabel.-active {
        color: $text;
        background: $primary 40%;
        text-style: bold;
    }
    """

    class Chosen(Message):
        """The user clicked a tab."""

        def __init__(self, tab: TabId) -> None:
            super().__init__()
            self.tab: TabId = tab
            """The tab that was clicked."""

    def __init__(self, active: TabId) -> None:
        """Make the bar.

        Args:
            active: The tab of the screen that shows the bar.
        """
        super().__init__(classes="tab-bar")
        self._active = active

    def compose(self) -> ComposeResult:
        """Make one label per tab."""
        for spec in TABS:
            yield TabLabel(spec, spec.id == self._active)
