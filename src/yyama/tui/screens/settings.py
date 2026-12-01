"""The Settings tab (PRD 5.1).

ROADMAP row 15 builds it: folders and theme.
"""

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


class SettingsScreen(YyamaScreen):
    """The Settings tab. Until ROADMAP row 15, it shows its title and the row that builds it."""

    TAB_ID = "settings"
    CSS_PATH = "settings.tcss"
    HELP = "The settings: the installs and models folders, and the theme."

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("Settings", classes="screen-title", markup=False)
        yield Static(
            "ROADMAP row 15 builds this screen: folders and theme.",
            classes="screen-placeholder",
            markup=False,
        )
