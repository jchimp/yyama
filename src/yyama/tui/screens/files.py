"""The Files tab (PRD 5.1).

ROADMAP row 13 builds it: local GGUF files: list, details, rename, remove.
"""

from textual.app import ComposeResult
from textual.widgets import Static

from yyama.tui.screens.base import YyamaScreen


class FilesScreen(YyamaScreen):
    """The Files tab. Until ROADMAP row 13, it shows its title and the row that builds it."""

    TAB_ID = "files"
    CSS_PATH = "files.tcss"
    HELP = "The GGUF files in the models folder: details, rename, remove."

    def compose_body(self) -> ComposeResult:
        """Make the title and the note of the row that builds the screen."""
        yield Static("Files", classes="screen-title", markup=False)
        yield Static(
            "ROADMAP row 13 builds this screen: local GGUF files: list, details, rename, remove.",
            classes="screen-placeholder",
            markup=False,
        )
