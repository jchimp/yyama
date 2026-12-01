"""The Dashboard tab (PRD 5.1).

ROADMAP row 11 builds it: servers, token chart, hardware charts, log, Start, Stop, Change
profile, View log.
"""

from dataclasses import dataclass

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


@dataclass(frozen=True)
class StartProfileTask:
    """A task from another screen for this tab: start this profile, as the Start action does.

    Send it with `go_to("dashboard", StartProfileTask(...))`. Row 11 handles it in `on_task`.
    """

    name: str
    """The profile name."""


class DashboardScreen(YyamaScreen):
    """The Dashboard tab. Until ROADMAP row 11, it shows its title and the row that builds it."""

    TAB_ID = "dashboard"
    CSS_PATH = "dashboard.tcss"
    HELP = (
        "The running servers, the charts of tokens per second and of the hardware, and the log "
        "of the selected server."
    )

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("Dashboard", classes="screen-title", markup=False)
        yield Static(
            (
                "ROADMAP row 11 builds this screen: servers, token chart, hardware charts, log, "
                "Start, Stop, Change profile, View log."
            ),
            classes="screen-placeholder",
            markup=False,
        )
